"""Render language-neutral Unicode line-break properties for character windows.

This generator prints the artifact; it does not edit source files or download data.
The application's runtime has no dependency on regex.
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from types import ModuleType

# Artifact identities of the Unicode property source, matching the project's existing generator.
REGEX_VERSION = "2026.9.10"
UNICODE_VERSION = "15.0.0"
# Unicode Line_Break property values: Ideographic, Conditional_Japanese_Starter,
# Complex_Context (UAX #14). These are property identifiers, never script/language names.
PROPERTY = r"[\p{lb=ID}\p{lb=CJ}\p{lb=SA}]"


def derive_ranges(regex: ModuleType) -> list[tuple[int, int]]:
    if regex.__version__ != REGEX_VERSION or unicodedata.unidata_version != UNICODE_VERSION:
        raise ValueError("Unicode generator input versions differ from the pinned artifact")
    text = "".join(chr(code) for code in range(sys.maxunicode + 1))
    ranges: list[tuple[int, int]] = []
    for match in regex.finditer(PROPERTY, text):
        character = match.group()
        if not character.isalpha():
            continue
        code = ord(character)
        if ranges and ranges[-1][1] + 1 == code:
            ranges[-1] = (ranges[-1][0], code)
        else:
            ranges.append((code, code))
    return ranges


def render_module(ranges: list[tuple[int, int]]) -> str:
    lines = [
        '"""Generated Unicode Line_Break properties; see generate_unicode_word_breaks.py.',
        "",
        f"Artifact inputs: regex {REGEX_VERSION}; Python Unicode {UNICODE_VERSION}.",
        "Character windows use alphabetic ID/CJ/SA property members; no script list.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from bisect import bisect_right",
        "",
        "# Artifact-bound: generated Unicode-property ranges, not hand-selected letters.",
        "CHARACTER_WINDOW_RANGES: tuple[tuple[int, int], ...] = (",
        *[f"    (0x{first:04X}, 0x{last:04X})," for first, last in ranges],
        ")",
        "_STARTS = tuple(first for first, _ in CHARACTER_WINDOW_RANGES)",
        "",
        "",
        "def is_character_window_letter(character: str) -> bool:",
        '    """Whether Unicode line breaking admits a character window at this letter."""',
        "",
        "    if not character.isalpha():",
        "        return False",
        "    code = ord(character)",
        "    index = bisect_right(_STARTS, code) - 1",
        "    return index >= 0 and code <= CHARACTER_WINDOW_RANGES[index][1]",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    import regex

    print(render_module(derive_ranges(regex)), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
