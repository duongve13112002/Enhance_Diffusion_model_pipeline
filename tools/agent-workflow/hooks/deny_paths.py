"""Deny-path admission shared by the worker hooks of Claude Code, Codex and Antigravity (decisions 911, 912, 915).

Without an OS sandbox (decision 908) the hooks are the only barrier between a worker and the deny table: `.secrets`
of every checkout, the CLI homes, the worktree lease directory and the configured extra paths. Invariant (fail
closed): a tool call is admitted only if every value that can name a filesystem location is a literal whose every
spelling (raw, NFKC, case-folded, either separator, trailing dots/spaces and stream suffixes removed, 8.3 aliases,
globs, links resolved) lies outside every deny root; a value the guard cannot reduce to such a literal is refused.

Accepted limit (Step 0 Q1, user-approved): the hook reads the command line, not what a program opens on its own
(`python x.py`, a recursive tool rooted above a deny root). Standard library only (hooks run with `python -B -I`).
"""

from __future__ import annotations

import contextlib
import fnmatch
import itertools
import os
import posixpath
import re
import sys
import unicodedata
import urllib.parse
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import process_guard as pg
import shell_targets as st

# safety-bound: characters that end a path token inside a larger word (code, option values, lists).
TOKEN_SPLIT = re.compile(r"[\s'\"()<>|;,={}]+")
# safety-bound: "exactly one character, a leading dot included". A bracket expression fnmatch cannot evaluate exactly
# is reduced to it before any split (review R1). NFKC- and casefold-stable, printable, and in no split set.
ONE_CHAR = "¤"
# safety-bound: placeholder for a reduced bracket that cannot match `.` (review T2), judged as fnmatch `[!.]`: one
# character that is never a dot, a superset of the bracket in every position. Same stability rules as ONE_CHAR.
NO_DOT = "¦"
# safety-bound: character classes that never hold `.` (an unknown class may: `[:punct:]`, `[:graph:]`).
DOTLESS_CLASSES = frozenset(
    ("alpha", "upper", "lower", "digit", "alnum", "xdigit", "space", "blank", "cntrl")
)
# safety-bound: glob metacharacters of bash, PowerShell and the Claude Glob tool (plus the reduced brackets).
GLOB_CHARS = frozenset("*?[" + ONE_CHAR + NO_DOT)
# safety-bound: characters that end a run of getopt-style option characters (review T1): a path may start right
# after any option character of the run, never after one of these (`-ihttps://x` is option i with a URL).
OPTION_STOP = frozenset("/\\.:=@<,~")
# safety-bound: bracket members fnmatch evaluates exactly and no later stage consumes; any other member (`:`, `,`,
# `=`, braces, `\`, quotes, space, classes) makes the whole bracket expression ONE_CHAR. No uppercase: the matcher
# casefolds, so an uppercase member could change the verdict against case-sensitive bash (review S1, `_fold_stable`).
BRACKET_SAFE = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._-")
# safety-bound: percent-decoding rounds judged per token (review R2); a token still changing after them is refused.
MAX_DECODE_ROUNDS = 4
# safety-bound: Unicode categories that can hide or fake a path (control, format, surrogate, private, unassigned).
SPOOF_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Co", "Cn"))
# safety-bound: a Windows 8.3 short-name component (`SECRET~1`, `CLAUDE~2.JSO`).
SHORT_NAME = re.compile(r"^([^~]*)~\d+(\.[^.]*)?$")
# protocol-bound: PowerShell keywords whose parenthesized part is a condition, not a command argument.
PS_KEYWORDS = frozenset(
    ("if", "elseif", "while", "until", "foreach", "for", "switch", "do", "catch", "trap", "param")
)
# protocol-bound: PowerShell operators that take a parenthesized operand that is a value, not a path argument.
PS_OPERATORS = frozenset(
    (
        *("-eq", "-ne", "-gt", "-ge", "-lt", "-le", "-like", "-notlike", "-match", "-notmatch"),
        *("-contains", "-notcontains", "-in", "-notin", "-and", "-or", "-not", "-xor", "-band"),
        *(
            "-bor",
            "-is",
            "-isnot",
            "-as",
            "-ceq",
            "-cne",
            "-ieq",
            "-ine",
            "=",
            "+",
            "-",
            "*",
            "/",
            "!",
        ),
    )
)
# safety-bound: brace expansion is bounded; past it the brace groups are judged as `*` (a wider pattern).
MAX_BRACE_WORDS = 64
# protocol-bound: bash extended-glob openers `@( +( ?( *( !(` (decision: judged as `*`, they can match any name).
EXTGLOB_OPENERS = frozenset("@+?*!")
# safety-bound: separators of the runs of a raw text that has no shell words (only whitespace: a bracket or an
# extglob group may hold quotes, `|` or `;`, so nothing narrower splits before the glob reducer, review R1/R3).
RUN_SPLIT = re.compile(r"\s+")
# safety-bound: a drive-rooted path that starts inside a token (`label:D:/x`, `file:///D:/x`).
INNER_DRIVE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:[/\\]")
# safety-bound: placeholder for a reduced glob group before `*` runs are merged.
GROUP_MARK = "\x00"
# safety-bound (fix round 5): a bash text that may hold an extglob group. The shared parser ends a word at every
# unquoted `(`, `)`, `|` or blank, but bash reads an extglob group's balanced parentheses (with any `|`, blank or
# operator inside) as part of one word; so those characters are swapped for private-use stand-ins before parsing
# and swapped back in the parsed, quote-removed word.
EXTGLOB_HINT = re.compile(r"[@?*+!]\(")
GROUP_CHARS = " \t\n;&|<>()"
GROUP_PROTECT = {ord(c): 0xE000 + ord(c) for c in GROUP_CHARS}
GROUP_RESTORE = {v: k for k, v in GROUP_PROTECT.items()}


class DenyError(ValueError):
    """The deny policy itself is invalid (a configuration or binding error, never a worker decision)."""


@dataclass(frozen=True)
class DenyPolicy:
    """Everything one admission needs; built by `policy()` from validated configuration only."""

    roots: tuple[
        tuple[str, ...], ...
    ]  # folded components of each absolute deny root (lexical and resolved)
    names: frozenset[str]  # folded component names denied anywhere (`.secrets`)
    home: str
    automatic_variables: frozenset[
        str
    ]  # folded variable names that never hold a path (`?`, `true`, ...)
    content_keys: frozenset[str]  # tool-input keys holding text, not paths: `key` or `Tool.key`
    pipe_filters: frozenset[
        str
    ]  # folded PowerShell commands that never bind piped objects to a path
    stdin_interpreters: frozenset[
        str
    ]  # folded program names that read a program from stdin when given none
    launchers: tuple[str, ...]
    max_tokens: int
    max_depth: int

    def describe(self) -> list[str]:
        return ["/".join(r) for r in self.roots] + sorted(self.names)


def fold(text: str) -> str:
    return unicodedata.normalize("NFKC", text).casefold()


def _components(text: str) -> list[str]:
    """Folded comparison components of an absolute path text (drive kept as `x:`)."""
    text = text.replace("\\", "/")
    parts: list[str] = []
    for index, raw in enumerate(p for p in text.split("/") if p not in ("", ".")):
        part = raw
        if not (index == 0 and re.fullmatch(r"[A-Za-z]:", part)) and ":" in part:
            part = part.split(":", 1)[0]  # NTFS stream suffix: `.secrets::$INDEX_ALLOCATION`
        if part != "..":
            part = part.rstrip(" .") or part  # Win32 drops trailing dots and spaces
        parts.append(fold(part))
    return parts


def _root_forms(path: Path) -> list[tuple[str, ...]]:
    forms = {tuple(_components(str(path)))}
    with contextlib.suppress(OSError, ValueError):
        forms.add(tuple(_components(os.path.realpath(path))))
    return sorted(forms)


def policy(
    section: Mapping[str, Any],
    *,
    root: Path,
    cwd: Path,
    home: Path,
    extra: Sequence[str] = (),
    launchers: Sequence[str] = (),
) -> DenyPolicy:
    """Build the deny policy from the validated `deny_guard` section plus a caller's extra absolute paths."""
    names = frozenset(fold(n) for n in section["deny_names"])
    bases = {root, cwd}
    container = root / section["checkout_container"]
    with contextlib.suppress(OSError):
        bases.update(e for e in container.iterdir() if e.is_dir())
    absolute: list[Path] = [base / name for base in bases for name in section["deny_names"]]
    absolute += [home / h for h in section["home_dirs"]]
    absolute += [root / p for p in section["root_paths"]]
    for item in [*section["extra_deny_paths"], *extra]:
        expanded = Path(os.path.expanduser(item)) if item.startswith("~") else Path(item)
        absolute.append(expanded if expanded.is_absolute() else root / expanded)
    roots: set[tuple[str, ...]] = set()
    for path in absolute:
        if not path.is_absolute():
            raise DenyError(f"deny root is not absolute: {path}")
        roots.update(_root_forms(path))
    if any(len(r) < 2 for r in roots):
        raise DenyError("a deny root may not be a drive or filesystem root")
    return DenyPolicy(
        roots=tuple(sorted(roots)),
        names=names,
        home=str(home),
        automatic_variables=frozenset(fold(v) for v in section["automatic_variables"]),
        content_keys=frozenset(section["content_keys"]),
        pipe_filters=frozenset(fold(v) for v in section["pipe_filters"]),
        stdin_interpreters=frozenset(fold(v) for v in section["stdin_interpreters"]),
        launchers=tuple(launchers),
        max_tokens=int(section["max_tokens"]),
        max_depth=int(section["max_depth"]),
    )


def _short_alias(part: str, name: str) -> bool:
    match = SHORT_NAME.match(part.upper())
    if not match:
        return False
    stem = re.sub(r"[^A-Z0-9]", "", match.group(1))
    target = re.sub(r"[^A-Z0-9]", "", name.upper())
    return not stem or target.startswith(stem)


def _is_glob(part: str) -> bool:
    return any(c in GLOB_CHARS for c in part)


def _part_match(part: str, deny: str, dot_wildcards: bool) -> bool:
    """A candidate component can name the deny component: equal, a glob matching it, or an 8.3 alias of it.
    Without `dot_wildcards` a wildcard does not match a leading dot unless the pattern spells the dot (glob default
    of the file tools); shells use `dot_wildcards=True` because PowerShell wildcards match dot names."""
    if part == deny:
        return True
    if _is_glob(part):
        # bash also negates with `[^...]`; fnmatch reads it as a set holding `^`. Both readings are judged.
        plain = part.replace(ONE_CHAR, "?").replace(NO_DOT, "[!.]")
        patterns = dict.fromkeys((plain, plain.replace("[^", "[!")))
        for pattern in patterns:
            # A leading bracket class that can match a dot (`[.]`, `[!a]`, `[+-.]`) spells it like a literal one, and
            # so does a reduced bracket (ONE_CHAR: it may have held a dot).
            cls = re.match(r"\[[!^]?\]?[^\]]*\]", pattern)
            spells_dot = (
                pattern.startswith(".")
                or part.startswith(ONE_CHAR)
                or bool(cls and fnmatch.fnmatchcase(".", cls.group(0)))
            )
            if not dot_wildcards and deny.startswith(".") and not spells_dot:
                continue
            if fnmatch.fnmatchcase(deny, pattern):
                return True
        return False
    return _short_alias(part, deny)


def _reaches(parts: Sequence[str], root: Sequence[str], dot_wildcards: bool) -> bool:
    """The candidate (possibly a glob with `**`) can name the root or something inside it."""
    if not root:
        return True
    if not parts:
        return False
    head = parts[0]
    if head == "**":
        if _reaches(parts[1:], root, dot_wildcards):
            return True
        if dot_wildcards or not root[0].startswith("."):
            return _reaches(parts, root[1:], dot_wildcards)
        return False
    return _part_match(head, root[0], dot_wildcards) and _reaches(
        parts[1:], root[1:], dot_wildcards
    )


def _names_hit(parts: Sequence[str], names: frozenset[str], dot_wildcards: bool) -> str | None:
    for part in parts:
        if part and set(part) <= {"*", "?", ONE_CHAR, NO_DOT}:
            continue  # a pure wildcard is judged against the concrete roots, not every name everywhere
        for name in names:
            if _part_match(part, name, dot_wildcards):
                return name
    return None


def _spellings(text: str, home: str, widened: set[str] | None = None) -> list[str] | str:
    """Absolute-or-relative path spellings of one token, or a refusal reason. Spellings widened from a
    drive-relative path are added to `widened` (their `**` must also enter dot directories)."""
    widened = set() if widened is None else widened
    out: list[str] = []
    for spelling in dict.fromkeys((text, unicodedata.normalize("NFKC", text))):
        if len(spelling) >= 2 and all(c in "/\\" for c in spelling[:2]):
            return "UNC or device path"
        if spelling.startswith("~"):
            rest = spelling[1:]
            if rest and rest[0] not in "/\\":
                return "`~user` path"
            spelling = home + rest
        if re.match(r"^[A-Za-z]:(?![/\\])", spelling):
            # `X:rest` is relative to the drive's own current directory, which may be any directory of that drive:
            # judged as `X:/**/rest` (a wider pattern), so a label like `a:b` passes when drive a: holds no deny root.
            rest = spelling[2:]
            if not rest or ".." in re.split(r"[/\\]", rest):
                return "drive-relative path"
            spelling = f"{spelling[:2]}/**/{rest}"
            widened.add(spelling)
        out.append(spelling)
        posix = spelling.replace("\\", "/")
        for pattern in (
            r"^/([A-Za-z])(?=/|$)",
            r"^/mnt/([A-Za-z])(?=/|$)",
            r"^/cygdrive/([A-Za-z])(?=/|$)",
        ):
            m = re.match(pattern, posix)
            if m:
                out.append(
                    m.group(1) + ":" + posix[m.end() :] if posix[m.end() :] else m.group(1) + ":/"
                )
    return out


def _is_absolute(text: str) -> bool:
    return bool(re.match(r"^[A-Za-z]:[/\\]", text)) or text.startswith(("/", "\\"))


def check_path(
    text: str, pol: DenyPolicy, bases: Sequence[Path], *, dot_wildcards: bool = True
) -> str | None:
    """Why `text` (one path-like token) is refused, or None. Every spelling is judged, lexically and resolved, and so
    is every path a prefix may hide (`file:///D:/x`, `label:D:/x`, `--opt=x`, `a,x`)."""
    if not text:
        return None
    if any(unicodedata.category(c) in SPOOF_CATEGORIES for c in text):
        return "a path-like word holds control, format or unassigned characters"
    variants = _decodings(text)
    if variants is None:
        return f"`{text[:80]}` is percent-encoded more than {MAX_DECODE_ROUNDS} times"
    for variant in variants:
        reason = _file_url_problem(variant, decoded=variant != text)
        if reason:
            return f"`{text[:80]}`: {reason}"
        for piece in _prefixed(variant):
            reason = _check_one(piece, pol, bases, dot_wildcards)
            if reason:
                return f"`{text[:80]}` hides a path behind a prefix: {reason}"
        reason = _check_one(variant, pol, bases, dot_wildcards)
        if reason:
            return (
                reason if variant == text else f"`{text[:80]}` decodes to a denied path: {reason}"
            )
    return None


def _decodings(text: str) -> list[str] | None:
    """`text` and its percent-decodings (`%2e` -> `.`, `%252e` -> `%2e` -> `.`), until stable; None when it still
    changes after MAX_DECODE_ROUNDS (review R2)."""
    out = [text]
    for _ in range(MAX_DECODE_ROUNDS):
        decoded = urllib.parse.unquote(out[-1])
        if decoded == out[-1]:
            return out
        out.append(decoded)
    return None


def _file_url_problem(text: str, *, decoded: bool) -> str | None:
    """A `file:` URL naming a remote host (a UNC path on Windows), or one whose decoding holds control characters."""
    found = re.search(r"(?i)(?<![A-Za-z0-9+.-])file:(?://([^/\\]*))?", text)
    if not found:
        return None
    host = found.group(1)
    if host is not None and host.casefold() not in ("", "localhost"):
        return f"a file URL with the remote host `{host[:40]}`"
    if decoded and any(unicodedata.category(c) in SPOOF_CATEGORIES for c in text):
        return "a file URL decodes to control or format characters"
    return None


def _prefixed(text: str) -> list[str]:
    """Every suffix of `text` a path may start at (review S2 invariant): the closure of the separator splits
    (`_split_pieces`) and the glue strips (`_unglued`), so `-d@x`, `file=@x`, `-F:label:@/d/x` all yield `x`. Each
    step returns suffixes of `text`, so the closure is bounded by len(text)."""
    found: dict[str, None] = {}
    todo = [text]
    while todo:
        current = todo.pop()
        for piece in (*_split_pieces(current), *_unglued(current)):
            if piece and piece != text and piece not in found:
                found[piece] = None
                todo.append(piece)
    return list(found)


def _split_pieces(text: str) -> list[str]:
    """Paths that may start inside a token: at an inner drive (`label:D:/x`), after each non-drive `:` with any
    `//` authority marker removed (`file:///D:/x` -> `/D:/x`, `label:/x`), and after each `=` or `,`."""
    pieces = [text[m.start() :] for m in INNER_DRIVE.finditer(text) if m.start()]
    for index, char in enumerate(text):
        drive = (
            char == ":"
            and index >= 1
            and text[index - 1].isalpha()
            and (index == 1 or not text[index - 2].isalnum())
            and text[index + 1 : index + 2] in ("/", "\\")
        )
        if char not in ":=," or drive:
            continue
        piece = text[index + 1 :]
        if char == ":" and piece.startswith("//"):
            piece = piece[2:]
        if re.match(r"^[A-Za-z]:(?![/\\])", piece):
            # A drive-relative piece is judged like a whole drive-relative token (`X:/**/rest`), and as a relative
            # path; a `..` in it would refuse the whole token, so only its relative reading is kept.
            if ".." not in re.split(r"[/\\]", piece[2:]):
                pieces.append(piece)
            pieces.append(piece[2:])
        elif piece:
            pieces.append(piece)
    return pieces


def _unglued(text: str) -> list[str]:
    """Paths glued behind a non-path prefix (review S2): after any run of `@`/`<` (`-d@x`, curl `@file`, `<x`),
    after every character of a leading option run, so bundles hide nothing (review T1: `grep -nf.secrets/x`,
    `tar -zxf/d/x`, `curl -#T.secrets/x`), after a lone `-` before a stop character (`-.secrets`, `-/d/x`), and
    after a Windows `/X` option run (review T3: `cl /I.secrets/x`, `/Fo.secrets\\x`). An option run ends at an
    OPTION_STOP character: `-F:` is option F with the value `:` (never the drive `F:`), `-ihttps://h` is option i with
    a URL (never the UNC `//h`). On an absolute POSIX path a `/` run is its first component, so `/usr/bin/x` also
    yields `/bin/x` (`/I/d/x` may be option I with the MSYS path `/d/x`): a tail re-rooted that way reaches a deny
    root only if it spells one, so ordinary paths stay admitted."""
    found = [text[m.end() :] for m in re.finditer(r"[@<]+", text)]
    if text[:1] in ("-", "/") and not text.startswith("//"):
        end = 1
        while end < len(text) and text[end] not in OPTION_STOP:
            end += 1
        found += [text[index:] for index in range(2, end + 1)]
        if text[0] == "-" and text[1:2] in OPTION_STOP:
            found.append(text[1:])
    return found


def _check_one(
    text: str, pol: DenyPolicy, bases: Sequence[Path], dot_wildcards: bool
) -> str | None:
    widened: set[str] = set()
    spellings = _spellings(text, pol.home, widened)
    if isinstance(spellings, str):
        return f"`{text[:80]}`: {spellings}"
    for spelling in spellings:
        dot_wildcards_here = dot_wildcards or spelling in widened
        candidates = [spelling] if _is_absolute(spelling) else [str(b / spelling) for b in bases]
        for candidate in candidates:
            lexical = candidate.replace("\\", "/")
            drive, rest = (
                (lexical[:2], lexical[2:]) if re.match(r"^[A-Za-z]:", lexical) else ("", lexical)
            )
            normal = drive + posixpath.normpath(rest or "/")
            forms = [_components(normal)]
            if not any(_is_glob(p) for p in forms[0]):
                try:
                    resolved = os.path.realpath(normal)
                except (OSError, ValueError):
                    return f"`{text[:80]}` cannot be resolved"
                forms.append(_components(resolved))
                try:
                    info = os.stat(resolved)
                except (OSError, ValueError):
                    info = None
                if info is not None and os.path.isfile(resolved) and info.st_nlink > 1:
                    return f"`{text[:80]}` is a hard-linked file (its other name may be denied)"
            for parts in forms:
                name = _names_hit(parts, pol.names, dot_wildcards_here)
                if name:
                    return f"`{text[:80]}` names the protected `{name}`"
                for root in pol.roots:
                    if _reaches(parts, root, dot_wildcards_here):
                        return f"`{text[:80]}` is inside a denied path"
    return None


def tokens(text: str, max_tokens: int) -> list[str] | None:
    """Path-like tokens of a word or a tool value; None when there are more than the inspection limit."""
    found: list[str] = []
    for token in TOKEN_SPLIT.split(text):
        if not token:
            continue
        found.append(token)
        if token.startswith("-") and ":" in token[1:]:
            found.append(token.split(":", 1)[1])  # PowerShell `-Path:D:/x`
        if len(found) > max_tokens:
            return None
    return found


def _fold_stable(body: str, negated: bool) -> bool:
    """True when a BRACKET_SAFE set `body` gives the same verdict to a character whether bash matches it
    case-sensitively or the guard matches both sides case-folded, or the folded verdict is the wider one (review S1).
    A positive set of lowercase letters, digits and `._-` only widens under folding. A negated set holding a letter
    narrows (`[!s]` stops matching `S`). A range is kept only between two lowercase letters or two digits: any other
    range may span `A-Z` (`[.-a]`), which folding moves out of it. Everything else is reduced to ONE_CHAR."""
    if negated and any(c.isalpha() for c in body):
        return False
    for index in range(1, len(body) - 1):
        if body[index] == "-":
            low, high = body[index - 1], body[index + 1]
            if not ((low.isdigit() and high.isdigit()) or (low.islower() and high.islower())):
                return False
    return True


def _bracket_end(text: str, start: int) -> tuple[int, bool, bool] | None:
    """(end, exact, holds a backslash) of the bracket expression opened at `start`. Exact means fnmatch evaluates it
    as bash would and no later stage consumes a member: only BRACKET_SAFE members (after an optional `!`/`^` and a
    leading `]`). A class (`[:alpha:]`, `[=e=]`, `[.x.]`), an escape or any other member is not exact.
    None: the `[` opens no expression (a `/` inside, or no closing `]`; bash reads it literally)."""
    index = start + 1
    negated = text[index : index + 1] in ("!", "^")
    if negated:
        index += 1
    body_start = index
    if text[index : index + 1] == "]":
        index += 1
    exact = True
    backslash = False
    while index < len(text):
        char = text[index]
        if char == "]":
            return index + 1, exact and _fold_stable(text[body_start:index], negated), backslash
        if char == "/":
            return None
        if char == "\\":
            exact, backslash = False, True
            index += 2  # bash: `\x` is the literal member `x` (so `[s\]]` holds `]`)
            continue
        if char == "[" and text[index + 1 : index + 2] in (":", "=", "."):
            exact = (
                False  # an unterminated class still makes the expression unevaluable: judged wider
            )
            close = text.find(text[index + 1] + "]", index + 2)
            if close >= 0:
                index = close + 2
                continue
        if char not in BRACKET_SAFE:
            exact = False
        index += 1
    return None


def _reduced_char(expression: str) -> str:
    """Placeholder for the non-exact bracket expression `expression` (`[...]`). NO_DOT when it provably cannot
    match `.` in bash (review T2): not negated, no escape, only DOTLESS_CLASSES, no literal `.` and no range that
    spans `.` (ASCII order, bash `globasciiranges`). Anything else is ONE_CHAR, which may also be a dot."""
    body = expression[1:-1]
    if body[:1] in ("!", "^") or "\\" in body:
        return ONE_CHAR
    classes = re.compile(r"\[([:=.])(.*?)\1\]")
    if any(m.group(1) != ":" or m.group(2) not in DOTLESS_CLASSES for m in classes.finditer(body)):
        return ONE_CHAR
    rest = classes.sub("", body)
    if "." in rest or re.search(r"\[[:=.]", rest):
        return ONE_CHAR
    for index in range(1, len(rest) - 1):
        if rest[index] == "-" and rest[index - 1] <= "." <= rest[index + 1]:
            return ONE_CHAR
    return NO_DOT


def _group_end(text: str, open_index: int) -> int | None:
    """Index of the `)` closing the `(` at `open_index`, or None."""
    depth = 0
    for index in range(open_index, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if depth == 0:
            return index
    return None


def _split_alternatives(body: str) -> list[str]:
    """Top-level `|` alternatives of an extglob body."""
    parts, depth, start = [], 0, 0
    for index, char in enumerate(body):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if char == "|" and depth == 0:
            parts.append(body[start:index])
            start = index + 1
    return [*parts, body[start:]]


def _extglob_options(opener: str, alternatives: list[str]) -> list[str]:
    """Strings an extglob group is judged as: exact for `@` and `?`; for `+`/`*` one repetition exactly and longer
    ones as `alternative*` (every repetition starts with one alternative); `!` as `*`."""
    repeated = [a + GROUP_MARK for a in alternatives]
    return {
        "@": alternatives,
        "?": ["", *alternatives],
        "+": [*alternatives, *repeated],
        "*": ["", *alternatives, *repeated],
        "!": [GROUP_MARK],
    }[opener]


def _product_size(segments: Sequence[Sequence[str]]) -> int:
    total = 1
    for segment in segments:
        total *= len(segment)
    return total


def _glob_alternatives(run: str, extglob: bool) -> list[str] | None:
    """Patterns fnmatch evaluates that together match at least what `run` matches (review R1/R3): a bracket that is
    not exact -> ONE_CHAR (it matches exactly one character), plus its literal reading when it holds a `\\` (a path
    separator on Windows); an extglob group -> its alternatives (`_extglob_options`); an unclosed group -> `*` to the
    end of the run. None: more than MAX_BRACE_WORDS alternatives (refused)."""
    segments: list[list[str]] = []
    groups: list[int] = []
    literal: list[str] = []
    index = 0
    while index < len(run):
        char = run[index]
        if extglob and char in EXTGLOB_OPENERS and run[index + 1 : index + 2] == "(":
            segments.append(["".join(literal)])
            literal = []
            end = _group_end(run, index + 1)
            if end is None:
                segments.append([GROUP_MARK])
                index = len(run)
                break
            options: list[str] = []
            for body in _split_alternatives(run[index + 2 : end]):
                inner = _glob_alternatives(body, extglob)
                if inner is None:
                    return None
                options += inner
            segments.append(_extglob_options(char, options))
            groups.append(len(segments) - 1)
            index = end + 1
            continue
        if char == "[":
            found = _bracket_end(run, index)
            if found is not None and not found[1]:
                segments.append(["".join(literal)])
                literal = []
                reduced = _reduced_char(run[index : found[0]])
                segments.append([reduced, run[index : found[0]]] if found[2] else [reduced])
                index = found[0]
                continue
        literal.append(char)
        index += 1
    segments.append(["".join(literal)])
    if _product_size(segments) > MAX_BRACE_WORDS:
        for group in groups:
            segments[group] = [
                GROUP_MARK
            ]  # past the bound an extglob group is judged as `*` (wider)
        if _product_size(segments) > MAX_BRACE_WORDS:
            return None
    words = dict.fromkeys("".join(p) for p in itertools.product(*segments))
    return [re.sub(r"\**\x00[\x00*]*", "*", w) for w in words]


def _brace_alternatives(run: str) -> list[str]:
    """Brace alternatives of one run (bash, Glob tools); past the bound every group is judged as `*`."""
    if "{" not in run:
        return [run]
    expanded = _expand_braces(run)
    if expanded is not None:
        return [re.sub(r"\**\x00[\x00*]*", "*", w) for w in expanded]
    wider = run
    for _ in range(MAX_BRACE_WORDS):
        reduced = re.sub(r"\{[^{}]*\}", GROUP_MARK, wider)
        if reduced == wider:
            break
        wider = reduced
    return [re.sub(r"\**\x00[\x00*]*", "*", wider)]


def check_text(
    text: str,
    pol: DenyPolicy,
    bases: Sequence[Path],
    *,
    dot_wildcards: bool = True,
    extglob: bool = True,
    word: bool = False,
) -> list[str]:
    """Refusal reasons for the path-like words of `text`. Invariant (review R1): the glob reducer sees a whole shell
    word (`word`: a walker word or one tool value) or a whole whitespace run of raw text before any `:`, `=`, `,`,
    brace or separator split, so a bracket or extglob group is never cut first. Brace alternatives are expanded
    after it; every pattern is then judged by a matcher that matches at least what the consumer would."""
    reasons: list[str] = []
    pieces: list[str] = []
    for run in [text] if word else RUN_SPLIT.split(text):
        if not run:
            continue
        alternatives = _glob_alternatives(run, extglob)
        if alternatives is None:
            reasons.append(f"`{run[:60]}` expands to more glob alternatives than the guard judges")
            continue
        for alternative in alternatives:
            pieces += _brace_alternatives(alternative)
    toks = tokens(" ".join(pieces), pol.max_tokens)
    if toks is None:
        return ["a value holds more path-like words than the inspection limit"]
    for token in toks:
        reason = check_path(token, pol, bases, dot_wildcards=dot_wildcards)
        if reason:
            reasons.append(reason)
    return reasons


def _expand_braces(word: str, limit: int = MAX_BRACE_WORDS) -> list[str] | None:
    """Bash brace alternatives of a word (`.{secrets,x}`); None when they exceed the limit. A literal group (`{x}`)
    does not hide a later one (`{x}/.s{e,}crets`); a range it cannot enumerate becomes a `*` group."""
    words = [word]
    for _ in range(8):
        out: list[str] = []
        changed = False
        for w in words:
            m = next(
                (
                    g
                    for g in re.finditer(r"\{([^{}]*)\}", w)
                    if "," in g.group(1) or ".." in g.group(1)
                ),
                None,
            )
            if m is None:
                out.append(w)
                continue
            body = m.group(1)
            if "," in body:
                options = body.split(",")
            else:
                lo, _, hi = body.partition("..")
                if lo.isdigit() and hi.isdigit() and abs(int(hi) - int(lo)) < limit:
                    step = 1 if int(hi) >= int(lo) else -1
                    options = [str(v) for v in range(int(lo), int(hi) + step, step)]
                elif len(lo) == 1 and len(hi) == 1:
                    step = 1 if ord(hi) >= ord(lo) else -1
                    options = [chr(v) for v in range(ord(lo), ord(hi) + step, step)]
                else:
                    options = [GROUP_MARK]  # steps, wide ranges: judged as `*`
            out += [w[: m.start()] + o + w[m.end() :] for o in options]
            changed = True
        words = out
        if len(words) > limit:
            return None
        if not changed:
            return words
    return None


def _variable_words(word: str, shell: str, walked: st.Walk, pol: DenyPolicy) -> list[str] | str:
    """A word with `$`: its literal expansions (variables bound to literals in this command), or a refusal."""
    var = st.PLAIN_VAR.get(shell)
    stripped = word.strip()
    if var is not None:
        whole = var.fullmatch(stripped)
        if whole:
            name = whole.group(1) or whole.group(2)
            if fold(name) in pol.automatic_variables:
                return []
        expanded = st._expand_target(st.Target(word, "argument", shell), walked)
        values = [t.word for t in expanded]
        if values and all("$" not in v for v in values):
            return values
    if shell == "ps" and re.fullmatch(r"\$\?", stripped) and "?" in pol.automatic_variables:
        return []
    return f"`{word[:60]}` is built at run time (a variable or expansion the guard cannot bind to a literal)"


def _ps_argument_subexpressions(walked: st.Walk) -> list[str]:
    """PowerShell `(...)`, `$(...)` or `@(...)` used as a command argument: its value is a run-time path."""
    found: list[str] = []
    for raw, _masked, shell in walked.texts:
        if shell != "ps":
            continue
        segments = pg._parse(raw, "ps", False).segments
        for prev, seg in itertools.pairwise(segments):
            if seg.after != "(" or not prev.words:
                continue
            first = str(prev.words[0])
            last = str(prev.words[-1])
            if pg._head(first) in PS_KEYWORDS or first.startswith(("$", "[", "@", "(")):
                continue
            if last.casefold() in PS_OPERATORS:
                continue
            found.append(f"`{first[:40]} ... (...)` passes a sub-expression result as an argument")
    return found


def _stdin_program(cmd: st.Cmd, pol: DenyPolicy) -> bool:
    name = cmd.name
    if not (name in pg.SHELLS or st.is_python(name) or fold(name) in pol.stdin_interpreters):
        return False
    args = [str(a) for a in cmd.args]
    if "-" in args:
        return True
    positional = [a for a in args if not a.startswith(("-", "/"))]
    if name == "cmd":
        positional = [a for a in args if not re.fullmatch(r"/[A-Za-z](:\w+)?", a)]
    return not positional and not cmd.stdin_text


def _protect_groups(text: str) -> str | None:
    """`text` with the parentheses of every unquoted extglob group, and the `|`, blanks and operators inside one,
    swapped for GROUP_PROTECT stand-ins; None when the quoting cannot be followed exactly (an unterminated quote,
    group or heredoc). Quotes, backslashes, comments and heredoc bodies follow bash (bash(1) QUOTING, Here
    Documents); a quoted or escaped character is never an operator."""
    out = list(text)
    stack: list[
        bool
    ] = []  # open parentheses: True for an extglob group (or any parenthesis inside one)
    depth = 0  # open extglob groups
    pending: list[pg.Heredoc] = []
    quote = ""
    plain_before = False  # the previous character was unquoted and unescaped
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        plain = False
        if quote == "'":
            quote = "" if c == "'" else quote
        elif quote == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                quote = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            quote = c
        elif c == "#" and depth == 0 and (i == 0 or text[i - 1] in GROUP_CHARS):
            eol = text.find("\n", i)
            i = n if eol < 0 else eol
            continue
        elif c == "<" and depth == 0 and text.startswith("<<", i) and not text.startswith("<<<", i):
            j = i + 2 + (text[i + 2 : i + 3] == "-")
            while j < n and text[j] in " \t":
                j += 1
            delim, expand, end = pg._read_delimiter(text, j)
            if end > j:
                pending.append(pg.Heredoc(delim, text[i + 2 : i + 3] == "-", expand))
                i = end
                continue
        elif c == "\n" and depth == 0 and pending:
            pos = i + 1
            for heredoc in pending:
                following = pg._read_heredoc_body(text, pos, heredoc)
                if following is None:
                    return None  # bash would read to the end: the guard cannot place the next word
                pos = following
            pending = []
            i = pos
            plain_before = False
            continue
        elif c == "(":
            group = depth > 0 or (plain_before and text[i - 1] in EXTGLOB_OPENERS)
            stack.append(group)
            if group:
                depth += 1
                out[i] = chr(GROUP_PROTECT[ord(c)])
        elif c == ")" and stack:
            if stack.pop():
                depth -= 1
                out[i] = chr(GROUP_PROTECT[ord(c)])
        elif depth > 0 and c in GROUP_CHARS:
            out[i] = chr(GROUP_PROTECT[ord(c)])
        else:
            plain = True
        plain_before = plain
        i += 1
    if quote or depth or pending:
        return None
    return "".join(out)


def _extglob_words(raw: str, pol: DenyPolicy, bases: Sequence[Path]) -> list[str]:
    """Refusals for the bash words of `raw` that hold an extglob group, judged whole and quote-removed (fix round 5).
    The walker's words end at the group's parentheses and the raw run keeps the quotes, so `.t"m"p/@(x)` was never
    judged as the `.tmp/x` bash expands it to. Quoted glob characters are judged as patterns (only wider)."""
    if not EXTGLOB_HINT.search(raw):
        return []
    protected = _protect_groups(raw)
    if protected is None:
        return [
            "the shell quoting around an extglob group cannot be followed exactly "
            "(an unterminated quote, group or heredoc)"
        ]
    reasons: list[str] = []
    for seg in pg._parse(protected, "bash").segments:
        words = [*seg.words, *(r.target for r in seg.redirects if r.target is not None)]
        for word in words:
            text = str(word)
            restored = text.translate(GROUP_RESTORE)
            if restored == text:
                continue  # no group: the walker judged this word already
            if "$" in restored or "`" in restored:
                reasons.append(
                    f"`{restored[:60]}` combines an extglob group with a run-time expansion"
                )
                continue
            reasons += check_text(restored, pol, bases, extglob=True, word=True)
    return reasons


def check_shell(command: str, tool: str, cwd: Path, pol: DenyPolicy) -> list[str]:
    """Refusal reasons for one shell command (empty: admitted). Exceptions propagate: callers deny on them."""
    walked = st.walk(command, tool, list(pol.launchers))
    reasons: list[str] = []
    if walked.too_deep:
        reasons.append("the command nests too deeply to inspect its paths")
    reasons += [
        f"{what}; the guard cannot tell which paths it reads"
        for _k, what in st.opaque_constructs(walked)
    ]
    reasons += _ps_argument_subexpressions(walked)
    writes = st.write_targets(walked)
    bases = st.cwd_candidates(cwd, writes.cwd_changes, st.shell_of(tool))
    if bases is None:
        reasons.append(
            "a `cd` to a run-time directory: relative paths after it cannot be classified"
        )
        bases = [cwd]
    for cmd in walked.cmds:
        words = [str(w) for w in cmd.words]
        words += [str(r.target) for r in cmd.redirects if r.target is not None]
        words += [str(w) for w in cmd.extra_writes]
        if (
            cmd.shell == "ps"
            and cmd.piped_in
            and cmd.head is not None
            and fold(cmd.name) not in pol.pipe_filters
        ):
            reasons.append(
                f"`{cmd.name}` takes its input from the pipeline (paths built at run time)"
            )
        if set(cmd.wrappers) & st.STDIN_ARG_WRAPPERS or fold(cmd.name) in st.STDIN_ARG_WRAPPERS:
            reasons.append(f"`{cmd.name or cmd.wrappers[0]}` takes its arguments from stdin")
        if cmd.head is not None and _stdin_program(cmd, pol):
            reasons.append(
                f"`{cmd.name}` starts a shell or interpreter that reads its program from stdin "
                "(later input is not checked by any hook)"
            )
        for word in words:
            values: list[str] = [word]
            if word in ("$", "@"):
                reasons.append("a `$(...)` or `@(...)` sub-expression is used as a value")
                continue
            if "$" in word:
                expanded = _variable_words(word, cmd.shell, walked, pol)
                if isinstance(expanded, str):
                    reasons.append(expanded)
                    continue
                values = expanded
            if cmd.shell == "bash" and "`" in word:
                reasons.append(f"`{word[:60]}` holds a command substitution")
                continue
            if cmd.shell == "cmd" and re.search(r"[%!]", word):
                reasons.append(f"`{word[:60]}` holds a cmd variable expanded at run time")
                continue
            # Quoting is ignored on purpose: braces or globs inside quotes only widen what is judged (fail closed).
            for value in values:
                reasons += check_text(value, pol, bases, extglob=cmd.shell == "bash", word=True)
    # The whole raw text too: literals in code the walker does not split into words (`[IO.File]::ReadAllText('x')`).
    for raw, _masked, raw_shell in walked.texts:
        reasons += check_text(raw, pol, bases, extglob=raw_shell == "bash")
        if raw_shell == "bash":
            reasons += _extglob_words(raw, pol, bases)
    return list(dict.fromkeys(reasons))


def _content_key(tool: str, key: str, pol: DenyPolicy) -> bool:
    return key in pol.content_keys or f"{tool}.{key}" in pol.content_keys


def check_tool_input(tool: str, tool_input: object, cwd: Path, pol: DenyPolicy) -> list[str]:
    """Key-agnostic scan of a non-shell tool's input (decision 913: no per-version tool schema): every string value
    except the configured content keys is read as path-like text."""
    reasons: list[str] = []

    def visit(value: object, key: str | None, depth: int) -> None:
        if depth > pol.max_depth:
            reasons.append("the tool input nests deeper than the inspection limit")
            return
        if isinstance(value, Mapping):
            for k, v in value.items():
                if not isinstance(k, str):
                    reasons.append("the tool input has a non-text key")
                    continue
                if _content_key(tool, k, pol):
                    continue
                visit(v, k, depth + 1)
        elif isinstance(value, list | tuple):
            for item in value:
                visit(item, key, depth + 1)
        elif isinstance(value, str):
            reasons.extend(check_text(value, pol, [cwd], dot_wildcards=False, word=True))

    visit(tool_input, None, 0)
    return list(dict.fromkeys(reasons))


def load_section(cfg: Mapping[str, Any]) -> Mapping[str, Any]:
    section = cfg.get("deny_guard")
    if not isinstance(section, Mapping):
        raise DenyError("guard_config has no deny_guard section")
    return section


def paths_text(paths: Iterable[str]) -> list[str]:
    return [p for p in paths if isinstance(p, str)]
