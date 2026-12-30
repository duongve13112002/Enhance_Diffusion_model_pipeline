"""Generate ``src/image_correction/knowledge_unicode.py`` from Unicode property data.

The knowledge service uses Script_Extensions for UTS #39 Highly Restrictive script
admission and Default_Ignorable_Code_Point for hidden character validation. This tool
derives those properties from the pinned ``regex`` module and renders the committed
tables. The service never imports ``regex``.

Usage, with the project ``.venv`` interpreter::

    python scripts/generate_knowledge_unicode_tables.py

Use ``--stdout`` to render without writing the target.

The tracked test ``test_unicode_tables_match_the_unicode_properties`` renders the module
again and compares bytes whenever the pinned ``regex`` version is installed.
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from pathlib import Path
from types import ModuleType

# Artifact-bound: the generator inputs the committed table was produced with.
GENERATOR_REGEX_VERSION = "2026.9.10"
GENERATOR_UNICODEDATA_VERSION = "15.0.0"
TARGET = Path(__file__).resolve().parents[1] / "src" / "image_correction" / "knowledge_unicode.py"
# Artifact-bound Unicode property identifiers used in UTS #39 §5.1.
NEUTRAL_SCRIPTS = frozenset({"COMMON", "INHERITED"})
ALL_SCRIPTS = -1  # The bitwise AND identity, representing the unrestricted script set.

Run = tuple[int, int, int]


def _script_properties(regex: ModuleType) -> dict[str, tuple[int, str]]:
    """Map each alias to its property value and canonical label."""
    script_values: dict[str, int] = regex._regex_core.PROPERTIES["SCRIPT"][1]
    aliases: dict[int, list[str]] = {}
    for name, value in script_values.items():
        aliases.setdefault(value, []).append(name)
    # The longest alias is the long property value name without separators.
    label_of = {value: max(sorted(names), key=len) for value, names in aliases.items()}
    return {name: (value, label_of[value]) for name, value in script_values.items()}


def derive_tables(regex: ModuleType) -> tuple[list[tuple[int, int]], list[Run], int, int]:
    """Return ignorable ranges, augmented script runs, Latin bit and writing-system bits."""
    properties = _script_properties(regex)
    script_values = {label: value for value, label in properties.values()}
    bits = {label: 1 << value for label, value in script_values.items()}
    first_augmented_bit = max(script_values.values()) + 1
    hanb = 1 << first_augmented_bit
    jpan = hanb << 1
    kore = jpan << 1
    writing_systems = hanb | jpan | kore

    # UTS #39 17.0.0 §5.1 assigns these writing-system bits to Script_Extensions.
    # Process Common and Inherited as ALL, even if a future set also lists another script.
    def augmented_bit(label: str) -> int:
        if label in NEUTRAL_SCRIPTS:
            return ALL_SCRIPTS
        match label:
            case "HANI":
                return bits[label] | writing_systems
            case "HIRAGANA" | "KATAKANA":
                return bits[label] | jpan
            case "HANGUL":
                return bits[label] | kore
            case "BOPOMOFO":
                return bits[label] | hanb
            case _:
                return bits[label]

    # Generate exact runs over assigned public Unicode 15.0.0 code points. Keep
    # Common/Inherited marks, digits and punctuation in the Script_Extensions lookup.
    text = "".join(
        character
        for code in range(sys.maxunicode + 1)
        if unicodedata.category(character := chr(code)) not in ("Cn", "Co", "Cs")
    )
    masks = dict.fromkeys(map(ord, text), 0)
    for label in sorted(script_values):
        bit = augmented_bit(label)
        for match in regex.finditer(rf"\p{{scx={label}}}", text):
            masks[ord(match.group())] |= bit

    if not all(masks.values()):
        raise RuntimeError("an assigned code point has no Script_Extensions value")
    runs: list[Run] = []
    for code, mask in masks.items():
        if runs and runs[-1][1] == code - 1 and runs[-1][2] == mask:
            runs[-1] = (runs[-1][0], code, mask)
        else:
            runs.append((code, code, mask))

    every = "".join(chr(code) for code in range(sys.maxunicode + 1))
    ignorable = [
        ord(match.group()) for match in regex.finditer(r"\p{Default_Ignorable_Code_Point}", every)
    ]
    ranges: list[tuple[int, int]] = []
    for code in ignorable:
        if ranges and ranges[-1][1] == code - 1:
            ranges[-1] = (ranges[-1][0], code)
        else:
            ranges.append((code, code))
    return ranges, runs, bits["LATIN"], writing_systems


def render_module(
    ranges: list[tuple[int, int]], runs: list[Run], latin_bit: int, writing_systems: int
) -> str:
    """Render the committed module text (already in ``ruff format`` form)."""

    import regex

    alias_lines = [
        f'    "{name.lower()}": "{label}",'
        for name, (_, label) in sorted(_script_properties(regex).items())
    ]
    lines = [
        '"""Unicode protocol tables for knowledge ingress text.',
        "",
        "Generated by ``scripts/generate_knowledge_unicode_tables.py``; do not edit by hand.",
        f"``SCRIPT_RUNS`` maps assigned Unicode {GENERATOR_UNICODEDATA_VERSION} code points to",
        "augmented script sets (UTS #39 17.0.0 §5.1), using Script_Extensions from",
        f"``regex`` {GENERATOR_REGEX_VERSION}. Private-use points and surrogates are excluded.",
        "",
        "``DEFAULT_IGNORABLE_RANGES`` is the Default_Ignorable_Code_Point property. The",
        "standard library cannot read these properties and the ``regex`` module that can is",
        "not a declared runtime dependency, so the tables are committed here. The tracked test",
        "``test_unicode_tables_match_the_unicode_properties`` renders this module again from",
        "``regex`` whenever the generator's ``regex`` version is installed.",
        '"""',
        "",
        "from __future__ import annotations",
        "",
        "from bisect import bisect_right",
        "",
        "# Artifact-bound: every Script property alias from the pinned Unicode database.",
        "SCRIPT_ALIASES: dict[str, str] = {",
        *alias_lines,
        "}",
        "",
        "",
        "def canonical_script(name: str) -> str | None:",
        '    """Resolve a Unicode Script alias; unknown or malformed aliases refuse."""',
        "",
        '    return SCRIPT_ALIASES.get(name.lower().replace("_", "").replace("-", ""))',
        "",
        "",
        "# Artifact-bound: the Unicode version the tables were generated for.",
        f'UNICODE_TABLE_VERSION = "{GENERATOR_UNICODEDATA_VERSION}"',
        "",
        "# Protocol-bound generated table: inclusive (first, last) Default_Ignorable_Code_Point",
        "# ranges, including the unassigned code points the property reserves.",
        "DEFAULT_IGNORABLE_RANGES: tuple[tuple[int, int], ...] = (",
    ]
    lines += [f"    (0x{first:04X}, 0x{last:04X})," for first, last in ranges]
    lines += [
        ")",
        "",
        "# Artifact-bound augmented script sets, represented by masks. ALL is the AND identity.",
        f"_ALL_SCRIPTS = {ALL_SCRIPTS}",
        f"_LATIN = 0x{latin_bit:X}",
        f"_EAST_ASIAN_WRITING_SYSTEMS = 0x{writing_systems:X}  # Hanb, Jpan, Kore",
        "",
        "# Inclusive (first, last, augmented script mask) runs in code point order.",
        "SCRIPT_RUNS: tuple[tuple[int, int, int], ...] = (",
    ]
    for first, last, mask in runs:
        value = "_ALL_SCRIPTS" if mask == ALL_SCRIPTS else f"0x{mask:X}"
        lines.append(f"    (0x{first:04X}, 0x{last:04X}, {value}),")
    lines += [
        ")",
        "",
        "_IGNORABLE_STARTS = tuple(first for first, _ in DEFAULT_IGNORABLE_RANGES)",
        "_RUN_STARTS = tuple(first for first, _, _ in SCRIPT_RUNS)",
        "",
        "",
        "def is_default_ignorable(character: str) -> bool:",
        '    """Return whether one code point has the Default_Ignorable_Code_Point property."""',
        "",
        "    code_point = ord(character)",
        "    index = bisect_right(_IGNORABLE_STARTS, code_point) - 1",
        "    return index >= 0 and code_point <= DEFAULT_IGNORABLE_RANGES[index][1]",
        "",
        "",
        "def _augmented_script_mask(character: str) -> int:",
        '    """Look up one code point. Values outside the table have no allowed script."""',
        "",
        "    code_point = ord(character)",
        "    index = bisect_right(_RUN_STARTS, code_point) - 1",
        "    if index >= 0:",
        "        _, last, mask = SCRIPT_RUNS[index]",
        "        if code_point <= last:",
        "            return mask",
        "    return 0",
        "",
        "",
        "def has_allowed_scripts(text: str) -> bool:",
        '    """Apply the UTS #39 §5.1 and §5.2 Highly Restrictive script criterion."""',
        "",
        "    resolved = _ALL_SCRIPTS",
        "    east_asian_cover = _EAST_ASIAN_WRITING_SYSTEMS",
        "    for character in text:",
        "        scripts = _augmented_script_mask(character)",
        "        resolved &= scripts",
        "        # For each Latin + writing system cover, only non-Latin sets constrain it.",
        "        if not scripts & _LATIN:",
        "            east_asian_cover &= scripts",
        "        if not (resolved or east_asian_cover):",
        "            return False",
        "    return True",
        "",
        "",
        "__all__ = [",
        '    "DEFAULT_IGNORABLE_RANGES",',
        '    "SCRIPT_ALIASES",',
        '    "SCRIPT_RUNS",',
        '    "UNICODE_TABLE_VERSION",',
        '    "canonical_script",',
        '    "has_allowed_scripts",',
        '    "is_default_ignorable",',
        "]",
        "",
    ]
    return "\n".join(lines)


def main() -> int:
    import regex

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stdout", action="store_true", help="print the generated module")
    args = parser.parse_args()
    if regex.__version__ != GENERATOR_REGEX_VERSION:
        print(f"regex {regex.__version__} is not the pinned {GENERATOR_REGEX_VERSION}")
        return 2
    if unicodedata.unidata_version != GENERATOR_UNICODEDATA_VERSION:
        print(f"unicodedata {unicodedata.unidata_version} is not {GENERATOR_UNICODEDATA_VERSION}")
        return 2
    ranges, runs, latin_bit, writing_systems = derive_tables(regex)
    rendered = render_module(ranges, runs, latin_bit, writing_systems).encode("utf-8")
    if args.stdout:
        sys.stdout.buffer.write(rendered)
    else:
        TARGET.write_bytes(rendered)
        print(f"wrote {len(runs)} script runs and {len(ranges)} ignorable ranges")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
