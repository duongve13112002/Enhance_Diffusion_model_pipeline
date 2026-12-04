"""Bounded shell admission for all worker nested-agent guards."""

from __future__ import annotations

import fnmatch
import re
import sys
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

import process_guard as pg
import shell_targets as st
from agent_names import (
    LAUNCH,
    PS_DASHES,
    PS_SMART_QUOTES,
    PYTHON_LINT_PATHS,
    RUFF_FORMAT_PATHS,
    SEARCH_PATH_GRAMMARS,
    VENV_PYTHON_LINT_PATHS,
    normal_part,
    program_names,
    strip_program_suffixes,
)
from process_guard import InvalidEncodedCommandError, ps_option

# Safety-bound shell grammar. This lexer certifies only an unexpanded, single
# command, so only those words can ever be replaced with inert data.
_SIMPLE_WORD = re.compile(r'''[^\s'"$`^\\|;&<>(){}\[\]*?!#%]+|'[^'\r\n]*'|"[^"$`\\\r\n]*"''')
_LITERAL_TILDE = re.compile(r"[\w./-]+(?:~[0-9]*)+")
_PS_CALL_PREFIX = re.compile(r"&[ \t]+")
_SHELL_OPERATORS = re.compile(r"[|;&\n(){}`]")
_ANSI_QUOTE = re.compile(r"\$'((?:\\.|[^'\\])*)'")
_ANSI_NUMERIC = re.compile(
    r"\\(?:x([0-9a-fA-F]{1,2})|u([0-9a-fA-F]{1,4})|U([0-9a-fA-F]{1,8})|([0-7]{1,3}))"
)
_LOOKUP_HEADS = frozenset(("get-command", "gcm", "invoke-item", "ii"))

# Known non-executable options. An unknown option disables all exemptions for
# the command, including options that launch helpers or reinterpret operands.
_SEARCH_FLAGS = {
    "-n",
    "-i",
    "-v",
    "-w",
    "-x",
    "-F",
    "-E",
    "-G",
    "-P",
    "-H",
    "-h",
    "-l",
    "-L",
    "-q",
    "-c",
    "-r",
    "-R",
    "-s",
    "-o",
    "--color=never",
    "--no-heading",
    "--line-number",
    "--ignore-case",
    "--fixed-strings",
}
_SELECT_SWITCHES = {"-simplematch", "-casesensitive", "-quiet", "-list", "-allmatches", "-notmatch"}
_PS_PATH_OPTIONS = {"-path", "-literalpath"}
_SELECT_VALUES = {"-encoding", "-context", "-include", "-exclude"}
_GET_CONTENT_SWITCHES = {"-raw", "-asbytestream", "-wait", "-force"}
_GET_CONTENT_VALUES = {
    "-encoding",
    "-tail",
    "-totalcount",
    "-head",
    "-first",
    "-readcount",
    "-delimiter",
    "-filter",
    "-include",
    "-exclude",
}
_RUFF_CHECK_SWITCHES = {"-q", "-v", "--quiet", "--verbose", "--no-cache", "--statistics"}
_RUFF_CHECK_VALUES = {"--output-format", "--select", "--ignore", "--target-version"}
_RUFF_FORMAT_MODES = {"--check", "--diff"}
_MYPY_SWITCHES = {
    "--strict",
    "--show-error-codes",
    "--no-incremental",
    "--pretty",
    "--no-color-output",
}
_MYPY_VALUES = {"--python-version", "--platform", "--follow-imports"}
_SED_PRINT = re.compile(r"(?:(?:[0-9]+|\$)(?:,(?:[0-9]+|\$))?)?p")
_PYTEST_SWITCHES = {
    "-q",
    "-v",
    "-qq",
    "-vv",
    "-x",
    "-s",
    "--collect-only",
    "--disable-warnings",
    "--strict-markers",
    "--strict-config",
}
_PYTEST_VALUES = {"-n", "-o", "--maxfail", "--basetemp", "--tb", "--import-mode"}
_PYTEST_SLOT_VALUES = _PYTEST_VALUES | {"-p"}
_GIT_READ = {"diff", "log", "show", "status", "ls-files", "ls-tree", "rev-parse", "blame", "grep"}
_GIT_READ_FLAGS = {
    "-s",
    "-b",
    "-p",
    "--short",
    "--porcelain",
    "--stat",
    "--numstat",
    "--name-only",
    "--name-status",
    "--oneline",
    "--no-patch",
    "--no-ext-diff",
    "--no-textconv",
    "--cached",
    "--staged",
    "--no-renames",
    "--check",
    "--quiet",
}
_GIT_MESSAGE_FLAGS = {
    "--no-edit",
    "--no-ff",
    "--ff-only",
    "--no-commit",
    "--no-verify",
    "--signoff",
    "--amend",
    "--allow-empty",
    "--quiet",
    "-q",
}
_COUNT = re.compile(r"[0-9]+")
_GIT_COMPACT_COUNT = re.compile(r"-(?:[Un])?[0-9]+")


class DenialError(ValueError):
    """A bounded, stable refusal that adapters can map to their protocols."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code


class InspectionError(DenialError):
    """Protected inspector failure with a stable stage for the host receipt."""

    def __init__(self, code: str, stage: str) -> None:
        super().__init__(code, "nested-agent command inspection failed")
        self.stage = stage


class DataMentionError(DenialError):
    """A refusal whose matched names appear only in proven data positions."""


PatternAtom = str | re.Pattern[str]


def pattern_atoms(text: str) -> tuple[list[PatternAtom], dict[int, list[int]]]:
    """Build a forward-only glob and brace graph; unmatched delimiters are literal."""
    atoms: list[PatternAtom] = []
    jumps: dict[int, list[int]] = {}
    groups: list[list[int]] = []
    last_bracket = text.rfind("]")
    index = 0
    while index < len(text):
        char = text[index]
        position = len(atoms)
        if char == "[" and index < last_bracket:
            # fnmatch's bracket syntax permits a leading ] after the optional negator.
            start = index + 1
            if text[start] in "!^":
                start += 1
            if text[start] == "]":
                start += 1
            end = text.find("]", start) if start <= last_bracket else -1
            if end >= 0:
                atom = text[index : end + 1]
                if atom.startswith("[^"):
                    atom = "[!" + atom[2:]
                atoms.append(re.compile(fnmatch.translate(atom)))
                index = end + 1
                continue
        if char == "{":
            groups.append([position])
        elif char == "," and groups:
            groups[-1].append(position)
        elif char == "}" and groups:
            group = groups.pop()
            jumps[group[0]] = [branch + 1 for branch in group]
            jumps[position] = [position + 1]
            for comma in group[1:]:
                jumps[comma] = [position + 1]
        if char != "*" or not atoms or atoms[-1] != "*":
            atoms.append(char)
        index += 1
    return atoms, jumps


def matches_pattern(name: str, atoms: list[PatternAtom], jumps: dict[int, list[int]]) -> bool:
    # Each atom advances at most len(name) offsets. Brace arms merge their
    # reachable offsets, and a star's union is the suffix from the first one.
    reachable = {0: {0}}
    for position, atom in enumerate(atoms):
        offsets = reachable.pop(position, None)
        if offsets is None:
            if not reachable:
                return False
            continue
        if position in jumps:
            for target in jumps[position]:
                reachable.setdefault(target, set()).update(offsets)
            continue
        if atom == "*":
            following = set(range(min(offsets), len(name) + 1))
        elif isinstance(atom, str):
            following = {
                offset + 1
                for offset in offsets
                if offset < len(name) and (atom == "?" or name[offset] == atom)
            }
        else:
            following = {
                offset + 1
                for offset in offsets
                if offset < len(name) and atom.fullmatch(name[offset])
            }
        if following:
            reachable.setdefault(position + 1, set()).update(following)
    return len(name) in reachable.get(len(atoms), set())


def pattern_hit(word: str, names: set[str]) -> bool:
    """Check a command or lookup pattern against the configured names."""
    last = re.split(r"[\\/]", normal_part(word))[-1]
    pattern = strip_program_suffixes(last)
    if not any(char in pattern for char in "*?[{"):
        return False
    atoms, jumps = pattern_atoms(pattern)
    return any(matches_pattern(name, atoms, jumps) for name in names)


def simple_words(command: str) -> list[tuple[str, int, int]]:
    """Return literal tokens and their source spans, or no exemptions."""
    # These delimiters differ between PowerShell and Bash. They are visible to
    # both inspection passes, and neither pass may mask arguments around them.
    if any(quote in command for quote in PS_SMART_QUOTES):
        return []
    tokens: list[tuple[str, int, int]] = []
    end = 0
    for match in _SIMPLE_WORD.finditer(command):
        gap = command[end : match.start()]
        if gap.strip(" \t") or (tokens and not gap):
            return []
        raw = match[0]
        if raw[0] not in "'\"" and "~" in raw and not _LITERAL_TILDE.fullmatch(raw):
            return []
        tokens.append((raw[1:-1] if raw[:1] in {"'", '"'} else raw, match.start(), match.end()))
        end = match.end()
    return tokens if not command[end:].strip(" \t") else []


def arguments(
    words: list[str],
    start: int,
    flags: set[str],
    values: set[str],
    data_values: set[str],
    *,
    powershell: bool = False,
    clusters: bool = False,
    git_counts: bool = False,
) -> tuple[list[int], dict[int, int]] | None:
    """Classify literal argv operands only when every option is understood."""
    operands: list[int] = []
    # Named data values retain their flag spelling when it shares the word.
    data: dict[int, int] = {}
    i = start
    while i < len(words):
        word = words[i]
        if word == "--":
            return operands + list(range(i + 1, len(words))), data
        if powershell:
            word = ps_option(word)
        elif word.startswith(tuple(PS_DASHES[1:])):
            return None
        flag, attached, value = word.partition(":" if powershell else "=")
        if powershell and flag.startswith("-"):
            if not flag.isascii():
                return None
            flag = flag.lower()
        prefix_length = len(flag) + 1 if attached else 0
        short_value = False
        if clusters and len(word) > 2 and word.startswith("-") and not word.startswith("--"):
            for index, letter in enumerate(word[1:], start=1):
                short = "-" + letter
                if short in flags:
                    continue
                if short not in values and short not in data_values:
                    return None
                flag = short
                value = word[index + 1 :]
                prefix_length = index + 1 if value else 0
                short_value = True
                break
            else:
                i += 1
                continue
        if (
            word in flags
            or (not attached and flag in flags)
            or (git_counts and _GIT_COMPACT_COUNT.fullmatch(word))
        ):
            i += 1
        elif git_counts and flag in {"-n", "--max-count", "--unified"}:
            index = i if attached else i + 1
            if index >= len(words) or not _COUNT.fullmatch(value if attached else words[index]):
                return None
            i = index + 1
        elif flag in values or flag in data_values:
            if (
                attached
                and not short_value
                and (not value or (not powershell and not flag.startswith("--")))
            ):
                return None
            if not prefix_length and (
                i + 1 >= len(words) or words[i + 1].startswith(tuple(PS_DASHES))
            ):
                return None
            index = i if prefix_length else i + 1
            if flag in data_values:
                data[index] = prefix_length
            i = index + 1
        elif word.startswith("-"):
            return None
        else:
            operands.append(i)
            i += 1
    return operands, data


def data_positions(
    found: tuple[list[int], dict[int, int]] | None, *, all_operands: bool
) -> dict[int, int]:
    if found is None:
        return {}
    operands, data = found
    if all_operands:
        data.update(dict.fromkeys(operands, 0))
    return data


def search_positions(words: list[str], head: str, *, all_operands: bool) -> dict[int, int]:
    if head == "select-string":
        if any("," in word for word in words):
            return {}
        paths = _PS_PATH_OPTIONS if all_operands else set()
        found = arguments(
            words,
            1,
            _SELECT_SWITCHES,
            _SELECT_VALUES | (_PS_PATH_OPTIONS - paths),
            {"-pattern"} | paths,
            powershell=True,
        )
    else:
        rg = head == "rg"
        flags = _SEARCH_FLAGS - {"-r"} if rg else _SEARCH_FLAGS
        values = {"-r", "--replace"} if rg else set()
        found = arguments(words, 1, flags, values, {"-e", "--regexp"}, clusters=True)
    if not all_operands and found is not None:
        operands, data = found
        return data or dict.fromkeys(operands[:1], 0)
    return data_positions(found, all_operands=all_operands)


def lint_module_start(
    words: list[str], enabled: Sequence[str], project_python: str | None
) -> int | None:
    head = words[0]
    project_head = project_python is not None and same_path(head, project_python)
    if not (
        (PYTHON_LINT_PATHS in enabled and head == "python")
        or (VENV_PYTHON_LINT_PATHS in enabled and project_head)
    ):
        return None
    option = 2 if words[1:2] == ["-B"] else 1
    return option + 1 if words[option : option + 2] in (["-m", "ruff"], ["-m", "mypy"]) else None


def same_path(word: str, expected: str) -> bool:
    if sys.platform == "win32":
        return word.replace("\\", "/") == expected.replace("\\", "/")
    return word == expected


def pytest_slot_start(words: list[str], project_python: str, project_test_slot: str) -> int:
    """Recognize the root test limiter with a literal, same-venv pytest child."""
    script = 2 if words[1:2] == ["-B"] else 1
    child = script + 2
    if (
        len(words) <= child
        or words[script + 1] != "--"
        or not same_path(words[0], project_python)
        or not same_path(words[script], project_test_slot)
        or not same_path(words[child], project_python)
    ):
        return 0
    module = child + (2 if words[child + 1 : child + 2] == ["-B"] else 1)
    return module + 2 if words[module : module + 2] == ["-m", "pytest"] else 0


def pytest_positions(words: list[str], start: int, value_options: set[str]) -> dict[int, int]:
    found = arguments(words, start, _PYTEST_SWITCHES, value_options, {"-k", "-m"})
    return data_positions(found, all_operands=True)


def lint_positions(words: list[str], start: int, enabled: Sequence[str]) -> dict[int, int]:
    tool = words[start : start + 2]
    if "ruff_check_paths" in enabled and tool == ["ruff", "check"]:
        found = arguments(words, start + 2, _RUFF_CHECK_SWITCHES, _RUFF_CHECK_VALUES, set())
    elif "mypy_paths" in enabled and tool[:1] == ["mypy"]:
        found = arguments(words, start + 1, _MYPY_SWITCHES, _MYPY_VALUES, set())
    elif RUFF_FORMAT_PATHS in enabled and tool == ["ruff", "format"]:
        first_arg = start + 2
        found = arguments(words, first_arg, _RUFF_FORMAT_MODES, set(), set())
        if found is None:
            return {}
        # A spelling after -- is a path, so it cannot turn formatting into a read.
        operands = set(found[0])
        if not any(
            word in _RUFF_FORMAT_MODES and index not in operands
            for index, word in enumerate(words[first_arg:], start=first_arg)
        ):
            return {}
    else:
        return {}
    return data_positions(found, all_operands=True)


def exempt_positions(words: list[str], enabled: Sequence[str]) -> dict[int, int]:
    head = words[0]
    ps_head = head.lower() if head.isascii() else ""
    if "output" in enabled and (head == "echo" or ps_head == "write-output"):
        return dict.fromkeys(range(1, len(words)), 0)
    search = "select-string" if ps_head == "select-string" else head
    if search in SEARCH_PATH_GRAMMARS:
        all_operands = SEARCH_PATH_GRAMMARS[search] in enabled
        if all_operands or "search_pattern" in enabled:
            return search_positions(words, search, all_operands=all_operands)
    if "get_content_paths" in enabled and ps_head == "get-content":
        return data_positions(
            arguments(
                words,
                1,
                _GET_CONTENT_SWITCHES,
                _GET_CONTENT_VALUES,
                _PS_PATH_OPTIONS,
                powershell=True,
            ),
            all_operands=True,
        )
    if head in {"ruff", "mypy"}:
        return lint_positions(words, 0, enabled)
    if (
        "sed_print_paths" in enabled
        and words[:2] == ["sed", "-n"]
        and len(words) >= 3
        and _SED_PRINT.fullmatch(words[2])
    ):
        return data_positions(arguments(words, 3, set(), set(), set()), all_operands=True)
    if "pytest_selection" in enabled:
        start = 1 if head == "pytest" else 3 if words[:3] == ["python", "-m", "pytest"] else 0
        if start:
            return pytest_positions(words, start, _PYTEST_VALUES)
    if head != "git" or len(words) < 2:
        return {}
    if "git_read" in enabled and words[1] in _GIT_READ:
        return data_positions(
            arguments(words, 2, _GIT_READ_FLAGS, set(), set(), git_counts=True),
            all_operands=True,
        )
    if "git_message" in enabled and words[1] in {"commit", "merge"}:
        found = arguments(words, 2, _GIT_MESSAGE_FLAGS, set(), {"-m", "--message"})
        return data_positions(found, all_operands=False)
    return {}


def mask_data(
    command: str,
    exemptions: Sequence[str],
    project_python: str | None = None,
    project_test_slot: str | None = None,
) -> str:
    call = _PS_CALL_PREFIX.match(command)
    offset = call.end() if call is not None else 0
    tokens = simple_words(command[offset:])
    if not tokens or tokens[0][1] != 0:
        return command
    words = [value for value, _start, _end in tokens]
    module = lint_module_start(words, exemptions, project_python)
    slot_start = 0
    if (
        "pytest_selection" in exemptions
        and project_python is not None
        and project_test_slot is not None
    ):
        slot_start = pytest_slot_start(words, project_python, project_test_slot)
    if module is not None:
        positions = lint_positions(words, module, exemptions)
    elif slot_start:
        positions = pytest_positions(words, slot_start, _PYTEST_SLOT_VALUES)
    elif call is not None:
        return command
    else:
        positions = exempt_positions(words, exemptions)
    # Replace whole proven data words with whitespace while retaining source
    # boundaries. All executable syntax and every unclassified input stays.
    parts: list[str] = []
    cursor = 0
    for index in sorted(positions):
        _value, start, end = tokens[index]
        start += offset
        end += offset
        prefix = positions[index]
        if prefix and command[start] in "'\"":
            start += 1
            end -= 1
        start += prefix
        parts.extend((command[cursor:start], " " * (end - start)))
        cursor = end
    parts.append(command[cursor:])
    return "".join(parts)


def decode_ansi(text: str) -> str:
    def scalar(match: re.Match[str]) -> str:
        digits, base = next(
            (part, radix)
            for part, radix in zip(match.groups(), (16, 16, 16, 8), strict=True)
            if part
        )
        value = int(digits, base)
        return chr(value) if value <= 0x10FFFF else match[0]

    return _ANSI_QUOTE.sub(lambda match: _ANSI_NUMERIC.sub(scalar, match[1]), text)


# Safety-bound grammar. These are known data consumers and their inert options.
# In particular, an arbitrary cmdlet parameter, executable or script is not a sink.
_PS_DATA_OPTIONS = {
    "select-string": (_SELECT_SWITCHES, _SELECT_VALUES | _PS_PATH_OPTIONS | {"-pattern"}),
    "get-childitem": (
        {"-recurse", "-name", "-force", "-file", "-directory"},
        _PS_PATH_OPTIONS | {"-filter", "-include", "-exclude", "-depth"},
    ),
    "get-content": (_GET_CONTENT_SWITCHES, _GET_CONTENT_VALUES | _PS_PATH_OPTIONS),
    "get-item": ({"-force"}, _PS_PATH_OPTIONS | {"-filter", "-include", "-exclude"}),
    "test-path": (
        {"-isvalid"},
        _PS_PATH_OPTIONS | {"-pathtype", "-filter", "-include", "-exclude"},
    ),
    "resolve-path": ({"-relative", "-force"}, _PS_PATH_OPTIONS | {"-relativebasepath"}),
    "select-object": (
        {"-unique"},
        {"-property", "-excludeproperty", "-expandproperty", "-first", "-last", "-skip"},
    ),
    "measure-object": (
        {"-line", "-word", "-character", "-sum", "-average", "-minimum", "-maximum"},
        {"-property"},
    ),
    "sort-object": (
        {"-unique", "-descending", "-casesensitive", "-stable"},
        {"-property", "-top", "-bottom"},
    ),
    "write-output": ({"-noenumerate"}, {"-inputobject"}),
    "out-file": (
        {"-append", "-force", "-noclobber"},
        {"-filepath", "-literalpath", "-inputobject", "-encoding", "-width"},
    ),
    "set-content": ({"-nonewline", "-force"}, _PS_PATH_OPTIONS | {"-value", "-encoding"}),
    "add-content": ({"-nonewline", "-force"}, _PS_PATH_OPTIONS | {"-value", "-encoding"}),
    "out-string": ({"-stream", "-nonewline"}, {"-width", "-inputobject"}),
}
_PS_COMPARISON = re.compile(
    r"-(?:[ci])?(?:notmatch|match|notlike|like|eq|ne|lt|le|gt|ge|notcontains|contains|notin|in)",
    re.I | re.ASCII,
)
_PS_MEMBER = re.compile(r"\$_(?:\.[a-z_][a-z_0-9]*)*", re.I | re.ASCII)
_PS_PROPERTY = re.compile(r"[a-z_][a-z_0-9]*", re.I | re.ASCII)
_PS_VARIABLE = re.compile(r"\$[^\W\d]\w*")
_PS_ARRAY_MEMBER = r"(?:'[^'\r\n]*'|\"[^\"$`\r\n]*\")"
_PS_ARRAY_LITERAL = re.compile(rf"\s*{_PS_ARRAY_MEMBER}(?:\s*,\s*{_PS_ARRAY_MEMBER})*\s*")
_STREAM_REDIRECT = re.compile(r"[0-9*]?(?:>>?|<)")
_BASH_COUNT = re.compile(r"-?[0-9]+")
_PS_BLOCK_HEADS = {"where-object", "foreach-object"}
_PS_PROVIDER = re.compile(r"(?:^|[:\\])(?:alias|function|variable|env):", re.I | re.ASCII)
_PS_WRITER_PATHS = {
    "set-content": _PS_PATH_OPTIONS,
    "add-content": _PS_PATH_OPTIONS,
    "out-file": {"-filepath", "-literalpath"},
}
_PS_FILE_PATH = re.compile(r"(?:[a-zA-Z]:[\\/])?[^:$]+")


def _data_options(
    words: list[str],
    start: int,
    switches: set[str],
    values: set[str],
    names: set[str],
    *,
    ps: bool = False,
    clusters: bool = False,
    writer_paths: set[str] | None = None,
) -> bool:
    found = arguments(words, start, switches, set(), values, powershell=ps, clusters=clusters)
    if found is None:
        return False
    if writer_paths is not None:
        paths = arguments(
            words, start, switches, values - writer_paths, writer_paths, powershell=True
        )
        if paths is None:
            return False
        operands, named = paths
        if not named and operands:
            named = {operands[0]: 0}
        if not named or any(
            not _PS_FILE_PATH.fullmatch(words[i][offset:]) for i, offset in named.items()
        ):
            return False
    positions = data_positions(found, all_operands=True)
    return all(
        not names & program_names(word[: positions[i]] if i in positions else word)
        for i, word in enumerate(words)
    )


def _data_command(
    words: list[pg.Word], shell: str, names: set[str], project_python: str | None
) -> bool:
    if not words:
        return False
    head = str(words[0])
    argv = list(map(str, words))
    ps = shell == "ps"
    if ps and words[0].literal:
        return len(words) == 1
    if words[0].quoted or not head.isascii() or names & program_names(head):
        return False
    if ps and head.lower() in _PS_DATA_OPTIONS:
        switches, values = _PS_DATA_OPTIONS[head.lower()]
        return _data_options(
            argv,
            1,
            switches,
            values,
            names,
            ps=True,
            writer_paths=_PS_WRITER_PATHS.get(head.lower()),
        )
    if head in {"grep", "rg"}:
        rg = head == "rg"
        flags = _SEARCH_FLAGS - {"-r"} if rg else _SEARCH_FLAGS
        # The existing search grammar handles clustered flags and attached operands.
        values = {"-e", "--regexp"} | ({"-r", "--replace"} if rg else set())
        return _data_options(argv, 1, flags, values, names, clusters=True)
    if head == "git" and len(words) >= 2:
        if argv[1] in {"commit", "merge"}:
            found = arguments(argv, 2, _GIT_MESSAGE_FLAGS, set(), {"-m", "--message"})
            return (
                found is not None
                and not found[0]
                and _data_options(argv, 2, _GIT_MESSAGE_FLAGS, {"-m", "--message"}, names)
            )
        if argv[1] in _GIT_READ:
            return _data_options(argv, 2, _GIT_READ_FLAGS | {"-n"}, {"--grep"}, names)
    if head in {"echo", "printf", "cat", "head", "tail"}:
        if head in {"head", "tail"}:
            argv = [w for w in argv if not _BASH_COUNT.fullmatch(w)]
        switches = {"-n", "-e", "-E"} if head == "echo" else set()
        values = {"-n", "--lines"} if head in {"head", "tail"} else set()
        return _data_options(argv, 1, switches, values, names)
    if head == "pytest":
        return _data_options(argv, 1, _PYTEST_SWITCHES, {"-k", "-m"}, names)
    if (
        head == "python" or (project_python is not None and same_path(head, project_python))
    ) and argv[1:3] == ["-m", "pytest"]:
        return _data_options(argv, 3, _PYTEST_SWITCHES, {"-k", "-m"}, names)
    return False


def _data_segment(data: pg.DataSegment, shell: str) -> bool:
    segment = data.segment
    if (
        segment.substitutions
        or any(h.expand for h in segment.heredocs)
        or (shell == "ps" and segment.here_strings)
    ):
        return False
    # Provider-qualified paths can mutate command aliases, functions or variables.
    # Plain drives and ordinary paths are sufficient for the data-only grammar.
    values = (*segment.words, *(r.target for r in segment.redirects if r.target is not None))
    if shell == "ps" and any(_PS_PROVIDER.search(w) for w in values):
        return False
    return all(
        r.target is not None
        and _STREAM_REDIRECT.fullmatch(r.op)
        and (shell == "bash" or (not r.op.endswith("<") and _PS_FILE_PATH.fullmatch(r.target)))
        for r in segment.redirects
    )


def _data_comparison(words: list[pg.Word], names: set[str], *, block: bool) -> bool:
    if len(words) != 3 or not _PS_COMPARISON.fullmatch(words[1]):
        return False
    field, operator, value = words
    field_pattern = _PS_MEMBER if block else _PS_PROPERTY
    return (
        bool(field_pattern.fullmatch(field))
        and not names & program_names(operator)
        and (
            value.literal
            or value == "@"
            or (not block and bool(value) and not value.startswith("-"))
        )
    )


def _data_only(walk: st.Walk, names: set[str], project_python: str | None) -> bool:
    if walk.too_deep or len(walk.texts) != 1:
        return False  # a substitution or recursive code reader exists anywhere in this walk
    text, _, shell = walk.texts[0]
    syntax = pg.DataSyntax()
    pg._parse(text, shell, data=syntax)
    if not syntax.valid or st.opaque_constructs(walk):
        return False
    # Check the whole syntax, so even a name-free executor following data wins.
    layout = syntax.layout
    index = 0
    needs_command = False
    while index < len(layout):
        item = layout[index]
        index += 1
        if isinstance(item, str):
            if item == "\n":
                continue
            return False
        segment = item.segment
        words = segment.words
        if not _data_segment(item, shell):
            return False
        if segment.assigned:
            original = item.words
            return (
                len(layout) == 1
                and len(original) == 3
                and _PS_VARIABLE.fullmatch(original[0]) is not None
                and original[1] == "="
                and original[2].literal
                and not names & program_names(original[2])
            )
        head = words[0].lower() if words and not words[0].quoted else ""
        if shell == "ps" and head in _PS_BLOCK_HEADS and not names & program_names(head):
            block = len(words) == 1
            if block:
                if index + 1 >= len(layout) or layout[index] != "{":
                    return False
                inner = layout[index + 1]
                if (
                    not isinstance(inner, pg.DataSegment)
                    or not _data_segment(inner, shell)
                    or inner.segment.assigned
                    or inner.segment.redirects
                ):
                    return False
                words = inner.segment.words
                index += 2
            else:
                words = words[1:]
            if head == "where-object":
                if not _data_comparison(words, names, block=block):
                    return False
                if words[-1] == "@" and not words[-1].quoted:
                    if index + 2 >= len(layout) or layout[index] != "(" or layout[index + 2] != ")":
                        return False
                    array = layout[index + 1]
                    if not isinstance(array, pg.DataSegment) or not _PS_ARRAY_LITERAL.fullmatch(
                        array.source
                    ):
                        return False
                    index += 3
            elif not (block and len(words) == 1 and _PS_MEMBER.fullmatch(words[0])):
                return False
            if block:
                if index == len(layout) or layout[index] != "}":
                    return False
                index += 1
        elif not _data_command(words, shell, names, project_python):
            return False
        needs_command = index < len(layout) and layout[index] == "|"
        if index < len(layout):
            if layout[index] not in ("|", ";", "\n"):
                return False
            index += 1
    return not needs_command


def _name_denial(walk: st.Walk, names: set[str]) -> str | None:
    for raw, _masked, kind in walk.texts:
        if names & program_names(raw) or (
            kind == "bash" and names & program_names(decode_ansi(raw))
        ):
            return "command starts or names an agent CLI"
    for cmd in walk.cmds:
        if any(names & program_names(word) for word in (*cmd.words, *cmd.extra_writes)):
            return "command starts or names an agent CLI"
        if cmd.head is not None:
            looked_up = cmd.args if cmd.name in _LOOKUP_HEADS else []
            if any(pattern_hit(word, names) for word in (cmd.words[cmd.head], *looked_up)):
                return "command pattern matches an agent CLI"
    return None


def check(
    command: object,
    profile: Mapping[str, Any],
    *,
    shells: Sequence[str],
    launchers: list[str],
    max_chars: int,
    max_operators: int,
    project_python: str | None = None,
    project_test_slot: str | None = None,
) -> None:
    stage = "command_input"
    try:
        if not isinstance(command, str) or not command.strip():
            raise DenialError("malformed_call", "shell tool requires a command")
        if len(command) > max_chars or len(_SHELL_OPERATORS.findall(command)) > max_operators:
            raise DenialError("command_too_large", "command is larger than the guard reads")
        if any(
            c not in "\t\n\r" and unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in command
        ):
            raise DenialError("text_spoof", "command carries control or format characters")
        stage = "inspection_policy"
        names = set(profile["nested_agent_programs"])
        source = command
        if profile["match_scope"] == LAUNCH:
            stage = "mask_data"
            command = mask_data(
                command, profile["nested_agent_exemptions"], project_python, project_test_slot
            )
        walks = []
        reason = None
        for shell in shells:
            stage = "shell_walk"
            walk = st.walk(command, shell, launchers, strict_encoded=True)
            if walk.too_deep:
                raise DenialError("command_too_deep", "command nesting exceeds the parser limit")
            stage = "name_scan"
            hit = _name_denial(walk, names)
            reason = reason or hit
            walks.append(walk)
        if reason is not None:
            stage = "data_proof"
            if source != command:
                # Masking preserves the refusal predicate but can remove the
                # argument a named option needs in order to prove its role.
                walks = [st.walk(source, shell, launchers, strict_encoded=True) for shell in shells]
            if all(_data_only(walk, names, project_python) for walk in walks):
                raise DataMentionError("nested_agent", reason)
            raise DenialError("nested_agent", reason)
    except InvalidEncodedCommandError as exc:
        raise InspectionError("invalid_encoded_command", "encoded_decode") from exc
    except DenialError:
        raise
    except BaseException as exc:
        raise InspectionError("hook_error", stage) from exc


def check_worker_shell(command: object, profile: Mapping[str, Any], cfg: Mapping[str, Any]) -> None:
    """Inspect both native shell dialects with the bound host guard settings."""
    check(
        command,
        profile,
        shells=("PowerShell", "Bash"),
        launchers=cfg["pytest_slot"]["launchers"],
        max_chars=cfg["max_command_chars"],
        max_operators=cfg["worker_runtime"]["nested_agent_max_operators"],
        project_python=sys.executable if sys.prefix != sys.base_prefix else None,
    )
