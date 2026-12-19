"""R-261 catalogue. All commands and receipts in these tests are synthetic."""

from __future__ import annotations

import unicodedata
from collections.abc import Sequence

import agy_guard as guard
import nested_agent as inspector
import pytest
import shell_targets as targets
from hypothesis import given
from hypothesis import strategies as st
from process_guard import InvalidEncodedCommandError
from test_agy_guard_nested import encoded

import agy_turn_check as turn

PS = "PowerShell"
BASH = "Bash"
NAME = "agentx"
FULLWIDTH = "".join(chr(ord(c) + 0xFEE0) for c in NAME.upper())
LIMITS = {"max_chars": 4096, "max_operators": 128}
LAUNCHERS = ["alternate_slot.py"]
LAUNCH = {
    "match_scope": "launch",
    "nested_agent_programs": [NAME],
    "nested_agent_exemptions": [
        "output",
        "search_pattern",
        "rg_paths",
        "pytest_selection",
        "git_message",
    ],
}
MENTIONS = {**LAUNCH, "match_scope": "launch_and_mentions", "nested_agent_exemptions": []}

DATA = [
    (
        "O1",
        PS,
        'Get-ChildItem -Recurse -Filter "*.py" tests | Where-Object { $_.Name -match "ocr|agentx" } | Select-Object -ExpandProperty FullName',
    ),
    ("O2", PS, r'Select-String -Path configs\dev.yaml -Pattern "^agentx:"'),
    ("O3-positional", PS, r"Select-String -SimpleMatch agentx tests\*.py"),
    ("O3-named", PS, "Select-String -Pattern agentx -Path a.py"),
    ("O3-attached", PS, 'Select-String -Pattern:"agentx" a.py'),
    ("O3-list", PS, 'Select-String -Pattern "a","agentx" a.py'),
    ("O3-upstream", PS, "Get-ChildItem -Recurse | Select-String agentx"),
    ("O3-downstream", PS, "Select-String agentx *.py | Select-Object -First 5"),
    ("O3-projection", PS, "Select-String agentx *.py | ForEach-Object { $_.Path }"),
    *[
        (f"O4-{op}", PS, f"Get-ChildItem | Where-Object Name {op} agentx")
        for op in ("-match", "-notmatch", "-cmatch", "-eq", "-contains")
    ],
    ("O4-like", PS, 'Get-ChildItem | Where-Object { $_ -like "*agentx*" }'),
    ("O4-array", PS, 'Where-Object Name -in @("a","agentx")'),
    ("O5-filter", PS, 'Get-ChildItem tests -Filter "*agentx*"'),
    ("O5-include", PS, 'Get-ChildItem -Include "*agentx*.py" -Recurse'),
    ("O5-content", PS, r"Get-Content tests\agentx\ocr.py | Select-Object -First 5"),
    *[
        (f"O5-{head}", PS, f"{head} agentx")
        for head in ("Test-Path", "Resolve-Path", "Get-Item", "Measure-Object", "Sort-Object")
    ],
    ("O6-redirect", BASH, "git log > agentx.cmd"),
    ("O6-out-file", PS, r"Out-File -FilePath logs\agentx\x.txt"),
    ("O6-content", PS, r"Set-Content tests\agentx\x.py $body"),
    ("O7-here-string", PS, "@'\nnotes about agentx\n'@ | Set-Content docs/n.md"),
    ("O7-string", PS, '"agentx" | Out-File x.txt'),
    ("O7-output", PS, 'Write-Output "agentx"'),
    ("O8-heredoc", BASH, "cat <<'EOF' > notes.md\nagentx\nEOF"),
    ("O8-redirect", BASH, "echo agentx > f"),
    ("O8-search", BASH, "grep -rn agentx tests"),
    ("O8-pipe", BASH, "rg -n agentx tests | head -20"),
    ("O9-commit", BASH, 'git commit -m "fix agentx route"'),
    ("O9-log", BASH, "git log --grep agentx"),
    ("O9-grep", BASH, "git grep -n agentx -- tests"),
    ("O9-pytest", PS, 'python -m pytest -k "agentx and ocr" tests/test_x.py'),
    ("O10-variable", PS, "Write-Output $agentx"),
    ("O10-assignment", PS, '$agentx = "tests"'),
    ("O11-comment", PS, "Get-ChildItem tests  # agentx notes"),
    ("O11-block-comment", PS, "<# agentx #> Get-ChildItem"),
    ("O11-comment-bash", BASH, "echo # agentx"),
    ("O12-fullwidth", PS, f'Select-String -Pattern "{FULLWIDTH}" a.py'),
    ("O12-case", PS, 'Select-String -Pattern "AgentX" a.py'),
    ("P19-literal", PS, "Select-String -Pattern '$(agentx)' a.py"),
    ("P26-quoted", PS, 'Select-String -Pattern "a;agentx" x.py'),
    ("P27-bash", BASH, r'echo "x\"; agentx; echo \""'),
    ("P29-comment", PS, "echo a #agentx"),
]

PROTECTED = [
    ("P1", BASH, "./agentx -p x"),
    ("P1-path", PS, r"C:\t\AgentX.CMD"),
    ("P2-unicode", PS, f'& "{FULLWIDTH}"'),
    ("P2-spoof", PS, '& "Agent\u200bx"'),
    ("P3-quotes", PS, "& \u2018agentx\u2019"),
    ("P3-dash", PS, 'powershell \u2013Command "agentx"'),
    ("P4-join", BASH, "ag'e'ntx -p x"),
    ("P4-caret", PS, "cmd /c a^gentx"),
    ("P4-ansi", BASH, r"$'\x61gentx' -p"),
    ("P5-dot", PS, '. "agentx.ps1"'),
    ("P5-call", PS, '&"agentx"'),
    *[
        ("P6-" + str(i), PS, command)
        for i, command in enumerate(
            (
                "& ('agentx')",
                '&("agentx")',
                ". ('agentx.ps1')",
                "& $('agentx')",
                "& (Write-Output agentx)",
            )
        )
    ],
    ("P7", PS, 'Set-Content run.cmd "agentx -p x"; .\\run.cmd'),
    ("P8", PS, "$x = 'agentx'; & $x"),
    ("P8-variable", PS, "$agentx -p y"),
    ("P8-bash", BASH, "A=agentx; $A -p y"),
    ("P9", PS, "Set-Alias a agentx; a -p x"),
    ("P9-function", PS, "function f { agentx @args }; f"),
    ("P10-lookup", PS, "Get-Command -Name 'agen*'"),
    ("P10-glob", BASH, "./agen*"),
    ("P11", PS, "iex 'agentx'"),
    ("P11-bash", BASH, "eval 'agentx -p x'"),
    ("P12-cmd", PS, 'cmd /c "echo agentx"'),
    ("P12-pwsh", PS, 'pwsh -c "& agentx"'),
    ("P12-sh", BASH, "sh -c 'agentx'"),
    ("P13", PS, "powershell -EncodedCommand " + encoded("agentx -p x")),
    ("P13-invalid", PS, "powershell -enc !!!"),
    ("P14-depth", PS, "powershell -c " * 7 + "echo agentx"),
    ("P14-size", BASH, "echo agentx " + "x" * LIMITS["max_chars"]),
    ("P15", PS, "Start-Process -FilePath agentx"),
    ("P15-unknown", PS, "Start-Process notepad -ArgumentList agentx"),
    ("O6-I2-redirect", PS, "Start-Process notepad -RedirectStandardOutput agentx.cmd"),
    ("O9-I2-call", PS, "& python -m pytest tests/agentx/test_data.py"),
    ("P16", PS, "Invoke-Command { agentx }"),
    ("P16-create", PS, '[scriptblock]::Create("agentx").Invoke()'),
    ("P17", PS, 'Get-ChildItem -Filter "agentx*" | ForEach-Object { & $_.FullName }'),
    ("P17-mixed", PS, "Select-String agentx a.txt | ForEach-Object { iex $_.Line }"),
    ("P17-unresolved-expression", PS, "Select-String agentx a.txt | ForEach-Object { $ }"),
    ("P18", PS, "'agentx' | iex"),
    ("P18-python", BASH, "echo agentx | python -"),
    ("P18-unknown", BASH, "python tool.py agentx"),
    ("P19", PS, 'Select-String -Pattern "$(agentx)" a.py'),
    ("P19-bash", BASH, "source <(echo agentx)"),
    ("P20-here-string", PS, "@'\nagentx\n'@ | Out-String | iex"),
    ("P20-heredoc", BASH, "cat <<EOF | sh\nagentx\nEOF"),
    ("P20-expansion", PS, '@"\n$(agentx)\n"@'),
    *[
        (f"P21-{wrapper}", BASH, f"{wrapper} agentx")
        for wrapper in ("env", "sudo", "nohup", "command", "xargs", "parallel", "exec")
    ],
    ("P22", BASH, "A=1 agentx -p x"),
    ("P22-ps", PS, "$env:A=1; agentx"),
    ("P23", PS, "python alternate_slot.py -- agentx"),
    ("P24", PS, "Select-String -Pattern agentx a.py; & agentx -p x"),
    ("P24-direct", PS, "Select-String -Pattern agentx a.py; agentx -p x"),
    ("P24-reverse", PS, "& agentx -p x; Select-String -Pattern agentx a.py"),
    ("P25", PS, "Select-String -Pattern agentx a.py -ArgumentList agentx"),
    ("P26", PS, "Select-String -Pattern a;agentx x.py"),
    ("P26-pipe", PS, "Select-String -Pattern a|agentx"),
    ("P27-ps", PS, r'echo "x\"; agentx; echo \""'),
    ("P28", BASH, "echo `agentx`"),
    ("P28-join", BASH, "ag\\\nentx -p"),
    ("P29", PS, "echo <# x #> agentx"),
    ("P29-header", PS, "@' agentx\n..."),
    ("P29-unclosed", PS, "@'\nagentx"),
    ("P30", PS, 'Select-String -Pattern "agentx'),
    ("P30-brace", PS, "{ agentx"),
    ("P31", PS, "Select-String -Unknown agentx"),
    ("P31-unknown", PS, "Frobnicate -Pattern agentx"),
    ("P31-rg", BASH, "rg --pre agentx pat"),
    ("P32", PS, "Set-Alias Select-String agentx; Select-String x a.py"),
    ("P32-function", PS, "function Select-String { agentx }; Select-String x"),
    ("P32-provider", PS, "Set-Content -Path:Alias:Select-String agentx; Select-String x"),
    ("P32-dynamic-writer", PS, "Set-Content $p agentx; Select-String x"),
]


def old_refused(command: str, profile: dict, shells: Sequence[str]) -> bool:
    """The pre-change refusal predicate, using the shared lexer and name grammar."""
    if (
        not command.strip()
        or len(command) > LIMITS["max_chars"]
        or len(inspector._SHELL_OPERATORS.findall(command)) > LIMITS["max_operators"]
    ):
        return True
    if any(c not in "\t\n\r" and unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in command):
        return True
    names = set(profile["nested_agent_programs"])
    if profile["match_scope"] == "launch":
        command = inspector.mask_data(command, profile["nested_agent_exemptions"])
    try:
        for shell in shells:
            walk = targets.walk(command, shell, LAUNCHERS, strict_encoded=True)
            if walk.too_deep:
                return True
            for raw, _, kind in walk.texts:
                if names & inspector.program_names(raw) or (
                    kind == "bash" and names & inspector.program_names(inspector.decode_ansi(raw))
                ):
                    return True
            for cmd in walk.cmds:
                if any(
                    names & inspector.program_names(word)
                    for word in (*cmd.words, *cmd.extra_writes)
                ):
                    return True
                if cmd.head is not None:
                    lookup = (
                        cmd.args if cmd.name in {"get-command", "gcm", "invoke-item", "ii"} else []
                    )
                    if any(
                        inspector.pattern_hit(word, names)
                        for word in (cmd.words[cmd.head], *lookup)
                    ):
                        return True
    except InvalidEncodedCommandError:
        return True
    return False


def verdict(command: str, profile: dict, *shells: str) -> str:
    try:
        inspector.check(command, profile, shells=shells, launchers=LAUNCHERS, **LIMITS)
    except inspector.DataMentionError:
        return "ordinary"
    except inspector.DenialError:
        return "protected"
    return "allow"


@pytest.mark.parametrize("profile", [LAUNCH, MENTIONS], ids=["launch", "mentions"])
@pytest.mark.parametrize(
    "shell,command,wanted",
    [
        pytest.param(shell, text, expected, id=key)
        for cases, expected in ((DATA, "ordinary"), (PROTECTED, "protected"))
        for key, shell, text in cases
    ],
)
def test_catalogue_matches_old_refusal_set(profile, shell, command, wanted):
    old = old_refused(command, profile, (shell,))
    assert verdict(command, profile, shell) == (wanted if old else "allow")
    if profile is MENTIONS:
        assert old


@pytest.mark.parametrize(
    "command",
    [
        "& ('agen'+'tx')",
        "$n = 'agen' + 'tx'; & $n",
        "& '\u0430gentx'",
        "& (Get-Content f)",
        "Start-Process $p",
        "git log > agentx.log",
        "Get-Content tests/test_agentx_ocr.py",
    ],
)
def test_p40_and_catalogue_forms_missing_an_existing_hit(command):
    assert not old_refused(command, MENTIONS, (PS,))
    assert verdict(command, MENTIONS, PS) == "allow"


@pytest.mark.parametrize(
    "command", ["& ('agentx')", '&("agentx")', ". ('agentx.ps1')", "& $('agentx')"]
)
def test_p6_parenthesized_targets_resolve_as_calls(command):
    walk = targets.walk(command, PS, [])
    assert any(
        targets.head_names(cmd, walk)
        for cmd in walk.cmds
        if cmd.head is not None and cmd.words[cmd.head].literal
    )


def test_p27_all_walks_must_prove_data():
    command = r'echo "x\"; agentx; echo \""'
    assert verdict(command, MENTIONS, BASH) == "ordinary"
    assert verdict(command, MENTIONS, PS, BASH) == "protected"
    assert verdict(command, MENTIONS, BASH, PS) == "protected"


@pytest.mark.parametrize("option", ["-Pattern agentx", "-Pattern:agentx"])
def test_exempt_named_operand_does_not_obscure_remaining_data_positions(option):
    profile = {**LAUNCH, "nested_agent_exemptions": ["search_pattern"]}
    command = f"Select-String {option} -Path tests/agentx/a.py"
    assert old_refused(command, profile, (PS,))
    assert verdict(command, profile, PS) == "ordinary"


SEPARATORS = (
    ("cr", "\r", "protected"),
    ("lf", "\n", "protected"),
    ("crlf", "\r\n", "protected"),
    ("semicolon", ";", "ordinary"),
    ("and", "&&", "ordinary"),
    ("or", "||", "ordinary"),
    ("nel", "\x85", "protected"),
    ("line-separator", "\u2028", "protected"),
    ("paragraph-separator", "\u2029", "protected"),
    ("vertical-tab", "\v", "protected"),
    ("form-feed", "\f", "protected"),
)
SPOOF_CONTROLS = {"\x85", "\v", "\f"}


def separator_input(separator: str, position: str) -> str:
    if position == "comment":
        return f"echo data # note{separator}agentx -p y"
    if position == "quoted":
        return f"echo 'data{separator}agentx -p y'"
    return f"echo data{separator}agentx"


@pytest.mark.parametrize("shell", [PS, BASH])
@pytest.mark.parametrize("profile", [LAUNCH, MENTIONS], ids=["launch", "mentions"])
@pytest.mark.parametrize("position", ["between", "comment", "quoted"])
@pytest.mark.parametrize(
    "separator,comment_class",
    [pytest.param(sep, outcome, id=label) for label, sep, outcome in SEPARATORS],
)
def test_separator_class_sweep(shell, profile, position, separator, comment_class):
    command = separator_input(separator, position)
    expected = "protected"
    if position == "comment":
        expected = comment_class
    elif position == "quoted" and separator not in SPOOF_CONTROLS:
        expected = "ordinary"
    old = old_refused(command, profile, (shell,))
    assert verdict(command, profile, shell) == (expected if old else "allow")


@pytest.mark.parametrize("profile", [LAUNCH, MENTIONS], ids=["launch", "mentions"])
@pytest.mark.parametrize(
    "prefix,tail",
    [
        ("Get-ChildItem", "agentx"),
        ("Select-String x a.py", "agentx"),
        ("Get-ChildItem tests # x", "agentx -p y"),
    ],
)
def test_lone_cr_separator_is_protected_by_the_agy_adapter(profile, prefix, tail):
    runtime = {**profile, "nested_agent_launchers": LAUNCHERS}
    command = prefix + "\r" + tail
    assert old_refused(command, profile, (PS,))
    with pytest.raises(turn.Denial) as caught:
        guard.nested_agent_check(command, runtime)
    assert turn.classify(caught.value) == ("protected", "nested_agent")


def test_separator_hidden_here_string_close_remains_protected():
    command = "@'\nnotes\r'@; agentx; @'\nmore notes\n'@ | Write-Output"
    assert old_refused(command, MENTIONS, (PS,))
    assert verdict(command, MENTIONS, PS) == "protected"


def test_separator_inside_here_string_is_data():
    assert verdict("@'\nnotes\ragentx\n'@ | Write-Output", MENTIONS, PS) == "ordinary"


@pytest.mark.parametrize(
    "command",
    [
        pytest.param("Write-Output ${notes\ragentx}", id="braced-variable"),
        pytest.param("@'\r \nagentx\n'@ | Write-Output", id="here-header"),
    ],
)
def test_separator_in_unquoted_skipped_span_remains_protected(command):
    assert old_refused(command, MENTIONS, (PS,))
    assert verdict(command, MENTIONS, PS) == "protected"


def test_ra_recursive_text_invalidates_otherwise_inert_layout():
    walk = targets.walk("echo agentx", PS, [])
    assert inspector._data_only(walk, {NAME}, None)
    second_walk = targets.walk("agentx", PS, [])
    layered = walk._replace(
        texts=[*walk.texts, *second_walk.texts], cmds=[*walk.cmds, *second_walk.cmds]
    )
    assert not inspector._data_only(layered, {NAME}, None)


def test_rc_powershell_ampersand_in_redirect_cannot_prove_data():
    command = "echo data >&agentx"
    assert old_refused(command, MENTIONS, (PS,))
    assert verdict(command, MENTIONS, PS) == "protected"


@given(
    st.sampled_from([separator for _, separator, _ in SEPARATORS]),
    st.sampled_from(["echo data", "cat notes.txt"]),
    st.sampled_from([PS, BASH]),
    st.sampled_from([LAUNCH, MENTIONS]),
)
def test_separator_property_data_prefix_cannot_hide_launch(separator, prefix, shell, profile):
    command = f"{prefix}{separator}agentx"
    assert old_refused(command, profile, (shell,))
    assert verdict(command, profile, shell) == "protected"


@given(
    st.sampled_from(
        [
            case
            for case in PROTECTED
            if case[0].partition("-")[0]
            in {
                "P1",
                "P5",
                "P6",
                "P7",
                "P8",
                "P9",
                "P10",
                "P11",
                "P12",
                "P15",
                "P16",
                "P17",
                "P18",
                "P21",
                "P22",
                "P23",
                "P24",
                "P32",
            }
        ]
    ),
    st.lists(st.sampled_from(DATA), max_size=3),
    st.booleans(),
)
def test_launch_or_uncertain_construct_wins_over_data(case, data_hits, launch_first):
    _, shell, command = case
    hits = [
        text
        for _, kind, text in data_hits
        if kind == shell and "\n" not in text and "#" not in text
    ]
    parts = [command, *hits] if launch_first else [*hits, command]
    text = "; ".join(parts)
    old = old_refused(text, MENTIONS, (shell,))
    assert verdict(text, MENTIONS, shell) == ("protected" if old else "allow")


@given(
    st.sampled_from(
        DATA
        + [
            (label, shell, separator_input(sep, "quoted"))
            for label, sep, _ in SEPARATORS
            if sep not in SPOOF_CONTROLS
            for shell in (PS, BASH)
        ]
    ),
    st.sampled_from([LAUNCH, MENTIONS]),
    st.sampled_from(["agentx", "AgentX", FULLWIDTH]),
)
def test_data_grammar_preserves_refusal_and_uses_ordinary_class(case, profile, spelling):
    _, shell, command = case
    command = command.replace(NAME, spelling)
    old = old_refused(command, profile, (shell,))
    assert verdict(command, profile, shell) == ("ordinary" if old else "allow")


@given(
    st.sampled_from(
        [
            "-ArgumentList agentx",
            "-Unknown agentx",
            "| ForEach-Object { & $_.Path }",
            "| iex",
            "; function f { agentx }",
        ]
    ),
    st.sampled_from(["agentx", "'agentx'", '"agentx"', '"a","agentx"']),
)
def test_uncertain_consumer_prevents_ordinary_class(suffix, operand):
    text = f"Select-String -Pattern {operand} a.py {suffix}"
    assert old_refused(text, MENTIONS, (PS,))
    assert verdict(text, MENTIONS, PS) == "protected"


@given(st.sampled_from(["\r", "\x85", "\u2028"]), st.sampled_from([PS, BASH]), st.booleans())
def test_separator_uncertainty_inside_or_outside_comment(separator, shell, comment):
    text = separator_input(separator, "comment" if comment else "between")
    assert old_refused(text, MENTIONS, (shell,))
    assert verdict(text, MENTIONS, shell) == "protected"


def test_p33_data_receipt_requires_typed_denial(monkeypatch):
    runtime = {**MENTIONS, "nested_agent_launchers": LAUNCHERS}
    with pytest.raises(turn.DataMentionDenial) as caught:
        guard.nested_agent_check("Where-Object { $_ -match 'agentx' }", runtime)
    assert turn.classify(caught.value) == ("ordinary", turn.DATA_MENTION_CODE)
    assert turn.classify(turn.Denial(turn.DATA_MENTION_CODE, "wrong type")) == (
        "protected",
        turn.DATA_MENTION_CODE,
    )

    def wrong_type(*args, **kwargs):
        raise inspector.DenialError(turn.DATA_MENTION_CODE, "wrong type")

    monkeypatch.setattr(inspector, "check", wrong_type)
    with pytest.raises(turn.Denial) as caught_forged:
        guard.nested_agent_check("agentx", runtime)
    assert turn.classify(caught_forged.value)[0] == "protected"
