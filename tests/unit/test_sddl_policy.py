"""Strict SDDL policy: recorded fixtures, verdict changes, an independent oracle, grammar edges.

The validator default-denies: an SDDL is accepted only when it matches the whole grammar
(owner, optional group, optional DACL of well-formed ACEs) and then passes the allowlists.
Expected verdicts come from the policy, not from running the code under test.
"""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass

import pytest
from hypothesis import given
from hypothesis import strategies as st

from image_correction import secrets as secrets_module
from image_correction.secrets import SecretLoader

U = "S-1-5-21-111-222-333-1001"
DOMAIN = "S-1-5-21-111-222-333"


def restricted(sddl: str, sid: str = U, token: str | None = None) -> bool:
    return SecretLoader._windows_sddl_is_restricted(sddl, sid, sid if token is None else token)


# id, SDDL, current SID, current token, verdict, reason. F04, F05, F09 and F28 differ from the
# pre-mortem catalogue: every verdict below was checked against the base validator (1577dfd3).
_FIXTURES = [
    ("F01", "O:S-1-5-21-1001G:SYD:P(A;;FA;;;S-1-5-21-1001)", "S-1-5-21-1001", None, True, ""),
    ("F02", "O:BAG:BAD:P(A;;FA;;;S-1-5-21-1001)", "S-1-5-21-1001", None, True, ""),
    ("F03", "O:SYG:SYD:P(A;;FA;;;SY)", "S-1-5-18", "SY", True, ""),
    (
        "F04",
        "O:LAG:BAD:P(A;;FA;;;LA)",
        "S-1-5-21-500",
        "LA",
        False,
        "pre-mortem said ACCEPT; the LA alias binds only a three-part domain SID, so the "
        "identity does not bind and everything is refused",
    ),
    ("F04b", "O:LAG:BAD:P(A;;FA;;;LA)", f"{DOMAIN}-500", "LA", True, "F04 with a real shape"),
    (
        "F05",
        "O:BAG:BAD:P(A;;FA;;;LA)(A;;FA;;;SY)",
        "S-1-5-21-500",
        "LA",
        False,
        "pre-mortem said ACCEPT; same reason as F04",
    ),
    ("F05b", "O:BAG:BAD:P(A;;FA;;;LA)(A;;FA;;;SY)", f"{DOMAIN}-500", "LA", True, "F05 real shape"),
    ("F06", "O:BAG:BAD:P(A;;FA;;;CO)(A;;FA;;;OW)", "S-1-5-21-1001", None, True, ""),
    ("F07", "O:BAG:BAD:NO_ACCESS_CONTROL", "S-1-5-21-1001", None, False, "NULL DACL"),
    ("F07b", "O:BAG:BAD:PNO_ACCESS_CONTROL", "S-1-5-21-1001", None, False, "protected NULL DACL"),
    ("F07c", "O:BAG:BAD:PAINO_ACCESS_CONTROL", "S-1-5-21-1001", None, False, "PAI NULL DACL"),
    ("F07d", "O:BAG:BAD:AINO_ACCESS_CONTROL", "S-1-5-21-1001", None, False, "AI NULL DACL"),
    ("F08", "O:BAG:BA", "S-1-5-21-1001", None, False, "no DACL"),
    (
        "F09",
        "O:BAG:BAD:P",
        "S-1-5-21-1001",
        None,
        True,
        "pre-mortem said REFUSE; an empty DACL grants nobody anything and the policy never "
        "requires a current-user grant (the read then fails with PermissionError)",
    ),
    ("F10", "O:BAG:BAD:P(A;;FR;;;WD)", "S-1-5-21-1001", None, False, "Everyone"),
    ("F11", "O:BAG:BAD:P(A;;FR;;;S-1-1-0)", "S-1-5-21-1001", None, False, "Everyone SID"),
    ("F12", "O:BAG:BAD:P(A;;FR;;;AU)", "S-1-5-21-1001", None, False, "Authenticated Users"),
    ("F13", "O:BAG:BAD:P(A;;FR;;;S-1-5-11)", "S-1-5-21-1001", None, False, "AU SID"),
    ("F14", "O:BAG:BAD:P(A;;FR;;;BU)", "S-1-5-21-1001", None, False, "Users"),
    ("F15", "O:BAG:BAD:P(A;;FR;;;S-1-5-32-545)", "S-1-5-21-1001", None, False, "Users SID"),
    ("F16", "O:BAG:BAD:P(A;;FR;;;LG)", "S-1-5-21-1001", None, False, "Guest"),
    ("F17", "O:BAG:BAD:P(A;;FR;;;S-1-5-21-999-1002)", "S-1-5-21-1001", None, False, "foreign"),
    ("F18", "O:S-1-5-21-999-1002G:SYD:P(A;;FA;;;SY)", "S-1-5-21-1001", None, False, "owner"),
    ("F19", "O:WDG:WDD:P(A;;FA;;;SY)", "S-1-5-21-1001", None, False, "world owner"),
    ("F20", "O:BAG:BAD:(A;;FA;;;SY)(A;ID;FR;;;BU)", "S-1-5-21-1001", None, False, "inherited"),
    ("F21", "O:BAG:BAD:P(OA;;FR;;;S-1-5-21-999-1002)", "S-1-5-21-1001", None, False, "object"),
    ("F22", 'O:BAG:BAD:P(XA;;FR;;;WD;(Title=="X"))', "S-1-5-21-1001", None, False, "callback"),
    ("F23", 'O:BAG:BAD:P(ZA;;FR;;;WD;(Title=="X"))', "S-1-5-21-1001", None, False, "callback"),
    ("F24", "O:LAG:BAD:P(A;;FA;;;LA)", "S-1-5-21-1001", "LA", False, "spoofed LA"),
    ("F25", "O:SYG:SYD:P(A;;FA;;;SY)", "S-1-5-21-1001", "SY", False, "spoofed SY"),
    ("F26", "O:BAG:BAD:P(A;;FA;;;S-1-5-21-1001)", "not-a-sid", "not-a-sid", False, "not a SID"),
    ("F27", "O:BAG:BAD:P(A;;FA;;;S-1-5-21-1001)", "S-1-5-21-1001", "", False, "empty token"),
    (
        "F28",
        "O:BAG:BAD:P(A;;FA;;;LA)(A;;FA;;;S-1-5-21-500)",
        "S-1-5-21-500",
        "LA",
        False,
        "pre-mortem said ACCEPT; same reason as F04",
    ),
    (
        "F28b",
        f"O:BAG:BAD:P(A;;FA;;;LA)(A;;FA;;;{DOMAIN}-500)",
        f"{DOMAIN}-500",
        "LA",
        True,
        "dual spelling, real shape",
    ),
]


@pytest.mark.parametrize(
    "sddl,sid,token,verdict",
    [pytest.param(*row[1:5], id=row[0]) for row in _FIXTURES],
)
def test_recorded_sddl_fixture_verdicts(
    sddl: str, sid: str, token: str | None, verdict: bool
) -> None:
    assert restricted(sddl, sid, token) is verdict


# SDDL strings this Windows emitted for real scratch files (probe, 2026-10-17), with the user
# SID as a placeholder. They are exactly what the native reader returns, so the strict grammar
# must parse every one of them; the verdict follows the policy.
_RECORDED_OS_SDDL = [
    (
        "inherited default (broad grants)",
        "O:{U}G:{D}-513D:AI(A;ID;0x1200a9;;;{D}-1006)(A;ID;0x1301bf;;;{D}-4287173396)"
        "(A;ID;0x1301bf;;;{D}-1003)(A;ID;0x1301bf;;;{D}-111162177)(D;ID;FA;;;{D}-1006)"
        "(A;ID;FA;;;BA)(A;ID;FA;;;SY)(A;ID;0x1301bf;;;AU)(A;ID;0x1200a9;;;BU)",
        False,
    ),
    ("protected current user and system", "O:{U}G:{D}-513D:PAI(A;;FA;;;SY)(A;;FA;;;{U})", True),
    (
        "protected plus Everyone read",
        "O:{U}G:{D}-513D:PAI(A;;FR;;;WD)(A;;FA;;;SY)(A;;FA;;;{U})",
        False,
    ),
    (
        "protected plus Users read (OS order differs from Get-Acl)",
        "O:{U}G:{D}-513D:PAI(A;;FR;;;BU)(A;;FR;;;WD)(A;;FA;;;SY)(A;;FA;;;{U})",
        False,
    ),
    # Round-tripped through the OS converter: callback conditions the OS spells with spaces,
    # nested groups and a quoted ")" and ";".
    ("OS callback, one group", 'O:BAG:SYD:(XA;;FR;;;WD;(@USER.Title == "PM"))', False),
    (
        "OS callback, nested and quoted",
        'O:BAG:SYD:(XA;;FR;;;SY;((@USER.Title == "a;)b") && ((@USER.Division == "Finance") '
        '|| (@USER.Division == "Sales"))))',
        True,
    ),
    (
        "OS object ACEs with GUIDs",
        "O:BAG:SYD:AI(OA;;CR;ab721a53-1e2f-11d0-9819-00aa0040529b;;SY)",
        True,
    ),
    ("OS deny callback", 'O:BAG:SYD:(XD;;FR;;;WD;(@USER.Title == "PM"))(A;;FA;;;SY)', True),
    ("OS empty DACL", "O:BAG:SYD:P", True),
]


@pytest.mark.parametrize(
    "sddl,verdict",
    [pytest.param(s.format(U=U, D=DOMAIN), v, id=label) for label, s, v in _RECORDED_OS_SDDL],
)
def test_every_recorded_os_sddl_parses_and_gets_the_policy_verdict(
    sddl: str, verdict: bool
) -> None:
    assert secrets_module._parse_sddl(sddl) is not None
    assert restricted(sddl) is verdict


# Verdict changes against the base validator (recorded by running both on each string).
# base was True for every row; the new verdict is False. The first ten strings are
# impossible for Windows to emit. The rest are emittable. A callback ACE whose condition nests
# parentheses made the base regex swallow the next ACE, so an allow ACE for a broad principal
# was never seen (a base fail-open, found by differential testing 2026-10-17). A NULL DACL with
# DACL flags in front grants everyone access, but the base only looked for ``D:NO_ACCESS_CONTROL``
# (fail-open, Sonnet review F1). A non-ASCII string literal in a callback condition is refused
# by design (Sonnet review F2): fail-closed, no broad grant involved.
_VERDICT_CHANGES = [
    ("unknown ACE type to Everyone", "O:BAG:BAD:P(ZZ;;FR;;;WD)"),
    ("unparsable ACE group", "O:BAG:BAD:P(A;FR;WD)"),
    ("text after D:", "O:BAG:BAD:garbage"),
    ("text after the ACE list", f"O:BAG:BAD:P(A;;FA;;;{U})x"),
    ("trailing S: section", f"O:BAG:BAD:P(A;;FA;;;{U})S:(ML;;NW;;;LW)"),
    ("seven fields in a plain ACE", f"O:BAG:BAD:P(A;;FA;;;{U};x)"),
    ("unterminated ACE", f"O:BAG:BAD:P(A;;FA;;;{U}"),
    ("unterminated quote", 'O:BAG:BAD:P(XA;;FA;;;SY;(@USER.a == "x))'),
    ("condition that is not one group", "O:BAG:BAD:P(XA;;FA;;;SY;cond)"),
    ("deny ACE with a malformed trustee", f"O:BAG:BAD:P(D;;FA;;;zz)(A;;FA;;;{U})"),
    (
        "emittable: nested condition hides a later broad grant",
        'O:BAG:SYD:P(XA;;FA;;;SY;((@USER.a == "x") && (@USER.b == "z")))(A;;FR;;;AU)',
    ),
    (
        "emittable: quoted paren hides a later broad grant",
        'O:BAG:SYD:P(XA;;FA;;;SY;(@USER.a == "x;)y"))(A;;FR;;;LG)',
    ),
    ("emittable: protected NULL DACL", "O:BAG:BAD:PNO_ACCESS_CONTROL"),
    ("emittable: PAI NULL DACL", "O:BAG:BAD:PAINO_ACCESS_CONTROL"),
    ("emittable: AI NULL DACL", "O:BAG:BAD:AINO_ACCESS_CONTROL"),
    ("emittable: AR NULL DACL", "O:BAG:BAD:ARNO_ACCESS_CONTROL"),
    ("emittable: non-ASCII callback literal", 'O:BAG:SYD:(XA;;FR;;;SY;(@USER.Title == "Über"))'),
    ("empty callback condition", "O:BAG:SYD:(XA;;FR;;;SY;())"),
    ("condition not starting with a parenthesis", "O:BAG:SYD:(XA;;FR;;;SY;a(b))"),
]


@pytest.mark.parametrize("sddl", [pytest.param(s, id=label) for label, s in _VERDICT_CHANGES])
def test_recorded_verdict_changes_are_all_refusals(sddl: str) -> None:
    assert restricted(sddl) is False


@pytest.mark.parametrize(
    "sddl",
    [
        pytest.param("O:garbageG:BAD:P(A;;FA;;;SY)", id="malformed owner"),
        pytest.param("O:G:BAD:P(A;;FA;;;SY)", id="empty owner"),
        pytest.param("O:bAG:BAD:P(A;;FA;;;SY)", id="lowercase owner"),
        pytest.param("G:BAD:P(A;;FA;;;SY)", id="no owner"),
        pytest.param("O:BAG:garbageD:P(A;;FA;;;SY)", id="malformed group"),
        pytest.param("O:BAG:BAD:NO_ACCESS_CONTROLx", id="text after NULL DACL"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;sy)", id="lowercase trustee"),
        pytest.param("O:BAG:BAD:P()", id="empty ACE"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;SY)(", id="dangling open"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;SY))", id="extra close"),
        pytest.param("O:BAG:BAD:PX(A;;FA;;;SY)", id="unknown DACL flag"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;SY)\n", id="newline"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;SY)é", id="non-ASCII"),
        pytest.param("O:BAG:BAD:P(A;;FA;;;SY)\x00", id="NUL"),
        pytest.param("", id="empty text"),
    ],
)
def test_malformed_text_is_refused(sddl: str) -> None:
    assert restricted(sddl) is False


@pytest.mark.parametrize("sddl", [s for _l, s in _VERDICT_CHANGES[:10]])
def test_the_ace_type_table_is_the_only_route_to_a_grant(sddl: str) -> None:
    assert secrets_module._parse_sddl(sddl) is None


_FLAG_SPELLINGS = [
    "".join(parts)
    for count in range(4)
    for parts in itertools.product(["P", "AI", "AR"], repeat=count)
]


@pytest.mark.parametrize("flags", _FLAG_SPELLINGS, ids=lambda f: f or "no-flags")
def test_a_null_dacl_is_refused_under_every_flag_spelling(flags: str) -> None:
    sddl = f"O:BAG:BAD:{flags}NO_ACCESS_CONTROL"
    parsed = secrets_module._parse_sddl(sddl)
    # It parses (so the refusal is the policy's, not a grammar accident) and carries no ACEs
    # to allowlist: a NULL DACL grants everyone access.
    assert parsed is not None and parsed.allowed_trustees is None
    assert restricted(sddl) is False
    assert restricted(f"O:{U}G:SYD:{flags}NO_ACCESS_CONTROL") is False
    # Anything after it, or a malformed spelling around it, is not a NULL DACL at all.
    assert secrets_module._parse_sddl(sddl + "x") is None
    assert secrets_module._parse_sddl(sddl + "(A;;FA;;;SY)") is None
    assert secrets_module._parse_sddl(f"O:BAG:BAD:{flags}XNO_ACCESS_CONTROL") is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("(a)", True),
        ('(")")', True),
        ('((a) && (b == "x;)"))', True),
        ("()", False),
        ("( )", False),
        ("(())", True),  # an inner group is content; the OS never emits it, the grammar allows it
        ("", False),
        ("a(b)", False),
        ("(a)b", False),
        ("(a)(b)", False),
        ("(a", False),
        ('("a)', False),
        (")(", False),
    ],
)
def test_a_callback_condition_is_exactly_one_non_empty_group(text: str, expected: bool) -> None:
    assert secrets_module._is_one_group(text) is expected


@pytest.mark.parametrize("condition", ["()", "( )", "a(b)", "(a)b", ""])
def test_a_callback_ace_with_a_malformed_condition_refuses_the_descriptor(condition: str) -> None:
    assert secrets_module._parse_sddl(f"O:BAG:SYD:(XA;;FR;;;SY;{condition})") is None
    assert restricted(f"O:BAG:SYD:(XA;;FR;;;SY;{condition})(A;;FA;;;SY)") is False


def test_non_ascii_text_in_a_callback_condition_is_refused_by_design() -> None:
    sddl = 'O:BAG:SYD:(XA;;FR;;;SY;(@USER.Title == "Über"))'
    assert secrets_module._parse_sddl(sddl) is None
    assert restricted(sddl) is False
    # The same descriptor with an ASCII literal is fine, so only the non-ASCII text decides.
    assert restricted(sddl.replace("Ü", "U")) is True


def test_ace_type_table_names_every_dacl_type_once() -> None:
    table = secrets_module._DACL_ACE_TYPES
    assert {t for t, kind in table.items() if kind.grants} == {"A", "OA", "XA", "ZA"}
    assert {t for t, kind in table.items() if not kind.grants} == {"D", "OD", "XD"}
    assert {t for t, kind in table.items() if kind.callback} == {"XA", "ZA", "XD"}


# Independent model: SDDL is built from data and the oracle never parses text.
_OWNER_OK = {U, "SY", "BA", "S-1-5-18", "S-1-5-32-544"}
_TRUSTEE_OK = _OWNER_OK | {"CO", "OW", "S-1-3-0", "S-1-3-4"}
_OWNERS = [*sorted(_OWNER_OK), "WD", "BU", "AU", "LA", "LG", f"{DOMAIN}-1002", "S-1-5-32-545"]
_TRUSTEES = [*sorted(_TRUSTEE_OK), "WD", "AU", "BU", "LG", "LA", "NS", f"{DOMAIN}-1002", "S-1-5-11"]
_BROAD = ["WD", "AU", "BU", "LG", "S-1-1-0", "S-1-5-11", "S-1-5-32-545", f"{DOMAIN}-1002"]
_GUID = "ab721a53-1e2f-11d0-9819-00aa0040529b"
_CONDITIONS = [
    '(@USER.Title == "PM")',
    '((@USER.a == "x") && (@USER.b == "z"))',
    '((@USER.a == "x;)y") && (@USER.b == "z"))',
    '(@USER.a == "(")',
]


@dataclass(frozen=True)
class Ace:
    kind: str
    flags: str
    rights: str
    trustee: str
    condition: str

    def text(self) -> str:
        guid = _GUID if self.kind in {"OA", "OD", "ZA"} else ""
        tail = f";{self.condition}" if self.kind in {"XA", "XD", "ZA"} else ""
        return f"({self.kind};{self.flags};{self.rights};{guid};;{self.trustee}{tail})"

    @property
    def grants(self) -> bool:
        return self.kind in {"A", "OA", "XA", "ZA"}


aces = st.builds(
    Ace,
    kind=st.sampled_from(["A", "OA", "XA", "ZA", "D", "OD", "XD"]),
    flags=st.sampled_from(["", "CI", "OICI", "ID", "CIIO", "NP"]),
    rights=st.sampled_from(["FA", "FR", "0x1200a9", "GA", "FRFX"]),
    trustee=st.sampled_from(_TRUSTEES),
    condition=st.sampled_from(_CONDITIONS),
)


@dataclass(frozen=True)
class Model:
    owner: str
    group: str | None
    dacl: str  # "absent", "null" or "present"
    flags: str
    aces: tuple[Ace, ...]

    def sddl(self, order: tuple[Ace, ...] | None = None) -> str:
        text = f"O:{self.owner}" + (f"G:{self.group}" if self.group else "")
        if self.dacl == "null":
            return text + "D:" + self.flags + "NO_ACCESS_CONTROL"
        if self.dacl == "absent":
            return text
        return text + "D:" + self.flags + "".join(a.text() for a in (order or self.aces))

    def verdict(self) -> bool:
        return (
            self.dacl == "present"
            and self.owner in _OWNER_OK
            and all(a.trustee in _TRUSTEE_OK for a in self.aces if a.grants)
        )


models = st.builds(
    Model,
    owner=st.sampled_from(_OWNERS),
    group=st.sampled_from([None, "SY", "BA", U]),
    dacl=st.sampled_from(["present", "present", "present", "null", "absent"]),
    flags=st.sampled_from(["", "P", "AI", "PAI", "AR", "PAR"]),
    aces=st.lists(aces, max_size=6).map(tuple),
)


@given(model=models)
def test_validator_matches_the_independent_oracle(model: Model) -> None:
    assert restricted(model.sddl()) is model.verdict()


@given(model=models, data=st.data())
def test_ace_order_never_changes_the_verdict(model: Model, data: st.DataObject) -> None:
    shuffled = tuple(data.draw(st.permutations(model.aces)))
    assert restricted(model.sddl(shuffled)) is restricted(model.sddl())


@given(
    model=models.filter(lambda m: m.dacl == "present"),
    broad=st.sampled_from(_BROAD),
    kind=st.sampled_from(["A", "OA", "XA", "ZA"]),
    position=st.integers(min_value=0, max_value=6),
    condition=st.sampled_from(_CONDITIONS),
)
def test_any_allow_ace_for_a_broad_principal_refuses_at_any_position(
    model: Model, broad: str, kind: str, position: int, condition: str
) -> None:
    ace = Ace(kind, "", "FR", broad, condition)
    items = list(model.aces)
    items.insert(min(position, len(items)), ace)
    assert (
        restricted(Model(model.owner, model.group, "present", model.flags, tuple(items)).sddl())
        is False
    )


_VALID_BASES = [
    f"O:BAG:SYD:P(A;;FA;;;{U})(A;;FA;;;SY)",
    'O:BAG:SYD:AI(XA;;FA;;;SY;((@USER.a == "x") && (@USER.b == "z")))(D;;FR;;;WD)',
    f"O:{U}G:SYD:PAI(OA;;CR;{_GUID};;BA)",
]


def _mutations(base: str) -> list[str]:
    # Every mutation leaves the grammar; each must be refused and parse to None.
    return [
        base + "x",
        base + "S:(ML;;NW;;;LW)",
        base + "D:P",
        re.sub(r"\((?:A|OA|XA|D)(?=;)", "(ZZ", base, count=1),
        base[:-1],
        base + "(",
        base.replace(";;", ";", 1),
        base.replace("O:", "O:x", 1),
        base + "\n",
        base + "é",
        base + "\x00",
        base.replace("D:", "D:Q", 1),
    ]


@pytest.mark.parametrize("base", _VALID_BASES)
def test_valid_bases_are_accepted_and_every_mutation_is_refused(base: str) -> None:
    assert restricted(base) is True
    for mutated in _mutations(base):
        assert secrets_module._parse_sddl(mutated) is None, mutated
        assert restricted(mutated) is False, mutated


# A reference grammar written separately from the scanner: whole-string regex with up to
# three nested condition groups. Verdict True must imply a match.
_Q = r'"[^"]*"'
_G1 = rf"\((?:[^()\"]|{_Q})*\)"
_G2 = rf"\((?:[^()\"]|{_Q}|{_G1})*\)"
_G3 = rf"\((?:[^()\"]|{_Q}|{_G2})*\)"
_PRINCIPAL = r"(?:[A-Z]{2}|S-1-(?:\d+|0x[0-9A-Fa-f]+)(?:-\d+){1,15})"
_FIELDS = rf"[A-Z]*;[0-9A-Za-z]*;[0-9A-Fa-f-]*;[0-9A-Fa-f-]*;{_PRINCIPAL}"
_ACE = rf"\((?:(?:A|OA|D|OD);{_FIELDS}|(?:XA|XD|ZA);{_FIELDS}(?:;{_G3})?)\)"
_REFERENCE = re.compile(
    rf"O:{_PRINCIPAL}(?:G:{_PRINCIPAL})?(?:D:(?:P|AR|AI)*(?:NO_ACCESS_CONTROL|(?:{_ACE})*))?"
)
_EDIT_ALPHABET = '();:AODGPIXSZ-0123456789"x \n\x00é'


@st.composite
def near_valid(draw: st.DrawFn) -> str:
    text = draw(st.sampled_from(_VALID_BASES))
    for _ in range(draw(st.integers(min_value=1, max_value=3))):
        index = draw(st.integers(min_value=0, max_value=len(text)))
        char = draw(st.sampled_from(_EDIT_ALPHABET))
        action = draw(st.sampled_from(["insert", "delete", "replace"]))
        if action == "insert":
            text = text[:index] + char + text[index:]
        elif action == "delete":
            text = text[:index] + text[index + 1 :]
        else:
            text = text[:index] + char + text[index + 1 :]
    return text


@given(text=st.one_of(near_valid(), st.text(max_size=120)))
def test_no_string_outside_the_reference_grammar_is_accepted(text: str) -> None:
    parsed = secrets_module._parse_sddl(text)
    verdict = restricted(text)
    if verdict:
        assert parsed is not None and _REFERENCE.fullmatch(text) is not None


@given(text=st.text(max_size=200))
def test_the_validator_never_raises_on_arbitrary_text(text: str) -> None:
    assert restricted(text) in {True, False}
    assert SecretLoader._windows_sddl_is_restricted(text, text, text) is False
