"""Leaf schema and comparison forms for the worker nested-agent policy."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

POLICY_FIELDS = ("nested_agent_programs", "match_scope", "nested_agent_exemptions")
# Shell tools with a command field in the PreToolUse envelope.
SHELL_TOOLS = {"Bash", "PowerShell", "Monitor"}
LAUNCH = "launch"
MENTIONS = "launch_and_mentions"
# Protocol-bound grammar identifiers. Profiles choose which grammars to enable.
RUFF_FORMAT_PATHS = "ruff_format_paths"
PYTHON_LINT_PATHS = "python_lint_paths"
VENV_PYTHON_LINT_PATHS = "venv_python_lint_paths"
SEARCH_PATH_GRAMMARS = {
    "rg": "rg_paths",
    "grep": "grep_paths",
    "select-string": "select_string_paths",
}
EXEMPTIONS = frozenset(
    {
        "search_pattern",
        "pytest_selection",
        "git_read",
        "git_message",
        "output",
        "get_content_paths",
        "ruff_check_paths",
        "mypy_paths",
        RUFF_FORMAT_PATHS,
        PYTHON_LINT_PATHS,
        VENV_PYTHON_LINT_PATHS,
        "sed_print_paths",
        *SEARCH_PATH_GRAMMARS.values(),
    }
)

# PowerShell CharTraits quote and dash families. The executable also accepts '/'
# on Windows. Cmdlet parameters use the dash family only.
PS_SINGLE_QUOTES = "'\u2018\u2019\u201a\u201b"
PS_DOUBLE_QUOTES = '"\u201c\u201d\u201e'
PS_SMART_QUOTES = PS_SINGLE_QUOTES[1:] + PS_DOUBLE_QUOTES[1:]
PS_DASHES = "-\u2013\u2014\u2015"
PS_EXE_PREFIXES = PS_DASHES + "/"
PS_QUOTE_TRANSLATION = str.maketrans(
    {**dict.fromkeys(PS_SINGLE_QUOTES[1:], "'"), **dict.fromkeys(PS_DOUBLE_QUOTES[1:], '"')}
)

# Shell token boundaries, quote joins and executable suffixes.
_SHELL_QUOTES = re.escape(PS_SINGLE_QUOTES + PS_DOUBLE_QUOTES)
NAME_SPLIT = re.compile(rf"[\s\\/{_SHELL_QUOTES}`=,;:|&<>(){{}}\[\]^$%+*?!#~@]+")
NAME_ESCAPES = re.compile(rf"[`^\\{_SHELL_QUOTES}]")
_PROGRAM_SUFFIXES = {
    ".exe",
    ".com",
    ".bat",
    ".cmd",
    ".ps1",
    ".psm1",
    ".vbs",
    ".js",
    ".mjs",
    ".cjs",
    ".sh",
}


def normal_part(part: str) -> str:
    """Canonical Unicode comparison form shared by profile and hook."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", part).casefold())


def strip_program_suffixes(text: str) -> str:
    end = len(text)
    while (dot := text.rfind(".", 0, end)) >= 0 and text[dot:end] in _PROGRAM_SUFFIXES:
        end = dot
    return text[:end]


def program_names(text: str) -> set[str]:
    """Read program tokens as written and after shell quote/escape joins."""
    folded = normal_part(text)
    found: set[str] = set()
    for reading in (folded, NAME_ESCAPES.sub("", folded)):
        for piece in NAME_SPLIT.split(reading):
            name = strip_program_suffixes(piece.rstrip(". ")).rstrip(". ")
            if name:
                found.add(name)
    return found


def agent_programs(value: object) -> list[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("nested_agent_programs: nonempty list required")
    names: list[str] = []
    for name in value:
        if (
            not isinstance(name, str)
            or program_names(name) != {name}
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in name)
        ):
            raise ValueError("nested_agent_programs: bare lower-case program name required")
        if name in names:
            raise ValueError("nested_agent_programs: duplicate entry")
        names.append(name)
    return names


def match_scope(value: object) -> str:
    if value not in (LAUNCH, MENTIONS) or not isinstance(value, str):
        raise ValueError("match_scope: expected launch or launch_and_mentions")
    return value


def policy(value: Mapping[str, Any]) -> dict[str, Any]:
    for field in POLICY_FIELDS:
        if field not in value:
            raise ValueError(f"nested-agent policy: missing {field}")
    names = agent_programs(value["nested_agent_programs"])
    scope = match_scope(value["match_scope"])
    exemptions = value["nested_agent_exemptions"]
    if not isinstance(exemptions, list) or any(
        not isinstance(entry, str) or entry not in EXEMPTIONS for entry in exemptions
    ):
        raise ValueError("nested_agent_exemptions: expected a list of known grammars")
    if len(set(exemptions)) != len(exemptions) or bool(exemptions) != (scope == LAUNCH):
        raise ValueError("nested_agent_exemptions: unique grammars required in launch scope only")
    return {
        "nested_agent_programs": names,
        "match_scope": scope,
        "nested_agent_exemptions": exemptions,
    }
