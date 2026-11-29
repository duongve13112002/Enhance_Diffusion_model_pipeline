"""Leaf schema and comparison forms for the worker nested-agent policy."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any

POLICY_FIELDS = ("nested_agent_programs", "match_scope", "nested_agent_exemptions")
LAUNCH = "launch"
MENTIONS = "launch_and_mentions"
# Protocol-bound grammar identifiers. Profiles choose which grammars to enable.
EXEMPTIONS = frozenset({"search_pattern", "pytest_selection", "git_read", "git_message", "output"})

# Shell token boundaries, quote joins and executable suffixes.
NAME_SPLIT = re.compile(r"[\s\\/'\"`=,;:|&<>(){}\[\]^$%+*?!#~@]+")
NAME_ESCAPES = re.compile(r"[`^\\'\"]")
PROGRAM_SUFFIX = re.compile(r"(?:\.(?:exe|com|bat|cmd|ps1|psm1|vbs|js|mjs|cjs|sh))+$")


def normal_part(part: str) -> str:
    """Canonical Unicode comparison form shared by profile and hook."""
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", part).casefold())


def program_names(text: str) -> set[str]:
    """Read program tokens as written and after shell quote/escape joins."""
    folded = normal_part(text)
    found: set[str] = set()
    for reading in (folded, NAME_ESCAPES.sub("", folded)):
        for piece in NAME_SPLIT.split(reading):
            name = PROGRAM_SUFFIX.sub("", piece.rstrip(". ")).rstrip(". ")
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
