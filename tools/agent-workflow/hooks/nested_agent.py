"""Bounded shell admission for all worker nested-agent guards."""

from __future__ import annotations

import fnmatch
import re
import unicodedata
from collections.abc import Mapping, Sequence
from typing import Any

import shell_targets as st
from agent_names import LAUNCH, PROGRAM_SUFFIX, normal_part, program_names

# Safety-bound shell grammar. This lexer certifies only an unexpanded, single
# command, so only those words can ever be replaced with inert data.
_SIMPLE_WORD = re.compile(r'''[^ \t\r\n'"$`^\\|;&<>(){}\[\]*?!#~%]+|'[^'\r\n]*'|"[^"$`\\\r\n]*"''')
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
_SELECT_VALUES = {"-path", "-literalpath", "-encoding", "-context", "-include", "-exclude"}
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


class DenialError(ValueError):
    """A bounded, stable refusal that adapters can map to their protocols."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code


def pattern_regex(text: str) -> re.Pattern[str] | None:
    """Translate a wildcard or brace pattern over comparison-form names.

    Unbalanced delimiters read literally.
    """
    if "{" not in text:
        pattern = text.replace("[^", "[!")
        return re.compile(fnmatch.translate(pattern)) if any(c in pattern for c in "*?[") else None
    out, depth, k = [], 0, 0
    while k < len(text):
        c = text[k]
        end = text.find("]", k + 2) if c == "[" else -1
        if c == "*":
            out.append(".*")
        elif c == "?":
            out.append(".")
        elif end > 0:
            body = text[k + 1 : end]
            negate = body[:1] in ("!", "^")
            out.append("[" + ("^" if negate else "") + re.escape(body[negate:]) + "]")
            k = end
        elif c == "{" and "}" in text[k:]:
            depth += 1
            out.append("(?:")
        elif c == "," and depth:
            out.append("|")
        elif c == "}" and depth:
            depth -= 1
            out.append(")")
        else:
            out.append(re.escape(c))
        k += 1
    if out == [re.escape(c) for c in text] or depth:
        return None
    return re.compile("".join(out))


def pattern_hit(word: str, names: set[str]) -> bool:
    """Check a command or lookup pattern against the configured names."""
    last = re.split(r"[\\/]", normal_part(word))[-1]
    regex = pattern_regex(PROGRAM_SUFFIX.sub("", last))
    return regex is not None and any(regex.fullmatch(n) for n in names)


def simple_words(command: str) -> list[tuple[str, int, int]]:
    """Return literal tokens and their source spans, or no exemptions."""
    tokens: list[tuple[str, int, int]] = []
    end = 0
    for match in _SIMPLE_WORD.finditer(command):
        gap = command[end : match.start()]
        if gap.strip(" \t") or (tokens and not gap):
            return []
        raw = match[0]
        tokens.append((raw[1:-1] if raw[:1] in {"'", '"'} else raw, match.start(), match.end()))
        end = match.end()
    return tokens if not command[end:].strip(" \t") else []


def arguments(
    words: list[str], start: int, flags: set[str], values: set[str], data_values: set[str]
) -> tuple[list[int], list[int]] | None:
    """Classify literal argv operands only when every option is understood."""
    operands: list[int] = []
    data: list[int] = []
    i = start
    while i < len(words):
        word = words[i]
        if word == "--":
            return operands + list(range(i + 1, len(words))), data
        flag, equals, _value = word.partition("=")
        if word in flags:
            i += 1
        elif flag in values or flag in data_values:
            if equals and not flag.startswith("--"):
                return None
            if i + 1 >= len(words) and not equals:
                return None
            if flag in data_values:
                data.append(i if equals else i + 1)
            i += 1 if equals else 2
        elif word.startswith("-"):
            return None
        else:
            operands.append(i)
            i += 1
    return operands, data


def search_positions(words: list[str]) -> list[int]:
    if words[0].casefold() == "select-string":
        # Named PowerShell syntax, with paths and options left visible to the scan.
        # Do not interpret commas, casts or unusual option binding as literal data.
        if any("," in word for word in words):
            return []
        lower = [word.casefold() if word.startswith("-") else word for word in words]
        found = arguments(lower, 1, _SELECT_SWITCHES, _SELECT_VALUES, {"-pattern"})
        if found is None:
            return []
        operands, data = found
        return data or operands[:1]
    found = arguments(words, 1, _SEARCH_FLAGS, set(), {"-e", "--regexp"})
    if found is None:
        return []
    operands, data = found
    return data or operands[:1]


def exempt_positions(words: list[str], enabled: Sequence[str]) -> list[int]:
    head = words[0]
    if "output" in enabled and (head == "echo" or head.casefold() == "write-output"):
        return list(range(1, len(words)))
    if "search_pattern" in enabled and (
        head in {"rg", "grep"} or head.casefold() == "select-string"
    ):
        return search_positions(words)
    if "pytest_selection" in enabled:
        start = 1 if head == "pytest" else 3 if words[:3] == ["python", "-m", "pytest"] else 0
        if start:
            found = arguments(words, start, _PYTEST_SWITCHES, _PYTEST_VALUES, {"-k", "-m"})
            return [] if found is None else found[0] + found[1]
    if head != "git" or len(words) < 2:
        return []
    if "git_read" in enabled and words[1] in _GIT_READ:
        found = arguments(words, 2, _GIT_READ_FLAGS, set(), set())
        return [] if found is None else found[0]
    if "git_message" in enabled and words[1] in {"commit", "merge"}:
        found = arguments(words, 2, _GIT_MESSAGE_FLAGS, set(), {"-m", "--message"})
        return [] if found is None else found[1]
    return []


def mask_data(command: str, exemptions: Sequence[str]) -> str:
    tokens = simple_words(command)
    if not tokens or tokens[0][1] != 0:
        return command
    positions = exempt_positions([value for value, _start, _end in tokens], exemptions)
    # Replace whole proven data words with whitespace while retaining source
    # boundaries. All executable syntax and every unclassified input stays.
    parts: list[str] = []
    cursor = 0
    for index in sorted(positions):
        _value, start, end = tokens[index]
        if command[start:end].startswith("--regexp="):
            start += len("--regexp=")
        elif command[start:end].startswith("--message="):
            start += len("--message=")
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


def check(
    command: object,
    profile: Mapping[str, Any],
    *,
    shells: Sequence[str],
    launchers: list[str],
    max_chars: int,
    max_operators: int,
) -> None:
    if not isinstance(command, str) or not command.strip():
        raise DenialError("malformed_call", "shell tool requires a command")
    if len(command) > max_chars or len(_SHELL_OPERATORS.findall(command)) > max_operators:
        raise DenialError("command_too_large", "command is larger than the guard reads")
    if any(c not in "\t\n\r" and unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in command):
        raise DenialError("text_spoof", "command carries control or format characters")
    try:
        names = set(profile["nested_agent_programs"])
        if profile["match_scope"] == LAUNCH:
            command = mask_data(command, profile["nested_agent_exemptions"])
        for shell in shells:
            walk = st.walk(command, shell, launchers, strict_encoded=True)
            if walk.too_deep:
                raise DenialError("command_too_deep", "command nesting exceeds the parser limit")
            for raw, _masked, kind in walk.texts:
                if names & program_names(raw) or (
                    kind == "bash" and names & program_names(decode_ansi(raw))
                ):
                    raise DenialError("nested_agent", "command starts or names an agent CLI")
            for cmd in walk.cmds:
                words = (*cmd.words, *cmd.extra_writes)
                if any(names & program_names(word) for word in words):
                    raise DenialError("nested_agent", "command starts or names an agent CLI")
                if cmd.head is not None:
                    looked_up = cmd.args if cmd.name in _LOOKUP_HEADS else []
                    if any(pattern_hit(word, names) for word in (cmd.words[cmd.head], *looked_up)):
                        raise DenialError("nested_agent", "command pattern matches an agent CLI")
    except DenialError:
        raise
    except BaseException as exc:
        raise DenialError("hook_error", "nested-agent command inspection failed") from exc


def check_worker_shell(command: object, profile: Mapping[str, Any], cfg: Mapping[str, Any]) -> None:
    """Inspect both native shell dialects with the bound host guard settings."""
    check(
        command,
        profile,
        shells=("PowerShell", "Bash"),
        launchers=cfg["pytest_slot"]["launchers"],
        max_chars=cfg["max_command_chars"],
        max_operators=cfg["worker_runtime"]["nested_agent_max_operators"],
    )
