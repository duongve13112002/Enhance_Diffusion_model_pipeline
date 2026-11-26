"""Decision 615 SID admission regressions; descriptors/tokens are labelled doubles."""

from __future__ import annotations

import json
from pathlib import Path

import guard_config as gc
import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_agy_round3 import CAPABILITY, HOST, agy, cb, native
from test_agy_round3 import boundary as boundary

TOOLS = Path(__file__).resolve().parents[1]
ENTRYPOINTS = ["agy", "codex", "guard"]
VALID_EXTRAS = [
    CAPABILITY,
    HOST,
    "S-1-5-80-1-2-3-4-5",
    "S-1-5-21-0-4294967295-0-4294967295",
    "S-1-5-80-0",
    "S-1-15-3-0",
]
BROAD_EXTRAS = [
    "S-1-1-0",
    *[f"S-1-2-{rid}" for rid in (0, 1, 2, 3, 4294967295)],
    *[f"S-1-3-{rid}" for rid in (0, 1, 2, 3, 4, 4294967295)],
    *[f"S-1-5-{rid}" for rid in range(1, 21)],
    *[f"S-1-5-32-{rid}" for rid in (0, 544, 545, 546, 999, 4294967295)],
    *[f"S-1-15-2-{rid}" for rid in (0, 1, 2, 3, 4294967295)],
    *[f"S-1-16-{rid}" for rid in (0, 4096, 8192, 16384, 4294967295)],
    native.TRUSTED_INSTALLER,
    "S-1-5-21-1-2-3",  # Domain SID, not a specific account/group RID.
    "S-1-5-21-1-2-3-4-5",
    "S-1-5-80",
    "S-1-15-3",
    "S-1-5-81-1",
    "S-1-15-4-1",
]
MALFORMED_SIDS = [
    "UNKNOWN",
    "ZZ",
    "",
    "S-1-5-4294967296",
    "S-1-05-21-1-2-3-4",
    "S-1-5-21-01-2-3-4",
    "S-1-5-21-1-2-3-4294967296",
    "S-1-281474976710656-1",
    "S-1-5",
    "S-1-5-21-1-2-3-",
    "s-1-5-21-1-2-3-4",
    " S-1-5-21-1-2-3-4",
    "S-1-5-21-1-2-3-4 ",
    "S-1-5-21-1-2-3-4\n",
    "S-1-5-21-\uff11-2-3-4",
    "S-1-5-21-\U0001d7d9-2-3-4",
    "S-1-5-21-1-2-3-+4",
    "S-1-5-21-1-2-3--4",
    "S-2-5-21-1-2-3-4",
    "S-1-5-" + "-".join(["1"] * 16),
]


def config_entry(entrypoint, extras, workers):
    """Return the real config validator, full input and owning principal block."""
    name = "guard_config.json" if entrypoint == "guard" else entrypoint + "_profiles.json"
    config = json.loads((TOOLS / name).read_text("utf8"))
    if entrypoint == "guard":
        data, principal, validate = config, config, gc.validate
    else:
        data = config["runtime"]
        # Resolve only unrelated example placeholders; parsing never executes this path.
        data[entrypoint + "_command"] = str(TOOLS / "tests/inert-never-executed.exe")
        if entrypoint == "agy":
            data["external_deny_paths"] = [
                str(TOOLS / "tests/private-canary"),
                *(
                    str(TOOLS / "tests/profile" / n)
                    for n in (".codex", ".claude", ".gemini", ".ssh")
                ),
            ]
            for name, schema in data["tool_schemas"].items():
                if name != "run_command":
                    schema.update(
                        path_key="TestPath", required=["TestPath"], types={"TestPath": "path"}
                    )
        principal = data["acl"]
        principal.update(
            git_command="C:/Program Files/Git/cmd/git.exe",
            powershell_command="C:/Windows/System32/WindowsPowerShell/v1.0/powershell.exe",
            icacls_command="C:/Windows/System32/icacls.exe",
        )  # Schema-only native fixtures, never executed.
        validate = agy.validate_runtime if entrypoint == "agy" else cb.validate_runtime
    principal.update(trusted_extra_principals=extras, worker_principals=workers)
    return validate, data, principal


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("sid", [*BROAD_EXTRAS, *MALFORMED_SIDS])
def test_config_extra_refusal_table(entrypoint, sid):
    validate, data, _ = config_entry(entrypoint, [sid], [])
    with pytest.raises(ValueError) as caught:
        validate(data)
    message = str(caught.value)
    assert repr(sid) in message
    for shape in ("S-1-5-21-a-b-c-RID", "S-1-5-80-...", "S-1-15-3-..."):
        assert shape in message


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("sid", VALID_EXTRAS)
def test_config_extra_acceptance_table(entrypoint, sid):
    validate, data, _ = config_entry(entrypoint, [sid], [])
    result = validate(data)
    principal = result if entrypoint == "guard" else result["acl"]
    assert principal["trusted_extra_principals"] == [sid]
    assert principal["worker_principals"] == []


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("value", [*MALFORMED_SIDS, True, False, -1, 1.0, "1000", None])
def test_config_worker_refusal_table(entrypoint, value):
    validate, data, _ = config_entry(entrypoint, [], [value])
    with pytest.raises(ValueError):
        validate(data)


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize(
    "value",
    [0, 1000, 2**64, *VALID_EXTRAS, *BROAD_EXTRAS, "S-1-281474976710655-0"],
)
def test_config_worker_acceptance_table(entrypoint, value):
    validate, data, _ = config_entry(entrypoint, [], [value])
    result = validate(data)
    principal = result if entrypoint == "guard" else result["acl"]
    assert principal["worker_principals"] == [value]


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("field", ["trusted_extra_principals", "worker_principals"])
@pytest.mark.parametrize("bad", [None, "not-a-list", [True], "missing", "duplicate"])
def test_config_required_unique_list_refuses(entrypoint, field, bad):
    validate, data, principal = config_entry(entrypoint, [], [])
    if bad == "missing":
        del principal[field]
    elif bad == "duplicate":
        principal[field] = [HOST, HOST]
    else:
        principal[field] = bad
    with pytest.raises(ValueError):
        validate(data)


@pytest.mark.parametrize("entrypoint", ENTRYPOINTS)
@pytest.mark.parametrize("sid", VALID_EXTRAS)
def test_config_worker_extra_overlap_refuses(entrypoint, sid):
    validate, data, _ = config_entry(entrypoint, [sid], [sid])
    with pytest.raises(ValueError, match="worker principal cannot be a trusted extra writer"):
        validate(data)


@given(
    st.one_of(
        st.text(max_size=180),
        st.builds(
            lambda authority, sub: "S-1-" + str(authority) + "-" + "-".join(map(str, sub)),
            st.integers(min_value=0, max_value=2**48 - 1),
            st.lists(st.integers(min_value=0, max_value=2**32 - 1), min_size=1, max_size=15),
        ),
        st.builds(
            lambda prefix, sub: prefix + "-" + "-".join(map(str, sub)),
            st.sampled_from(["S-1-5-21", "S-1-5-80", "S-1-15-3", "S-1-5-32"]),
            st.lists(st.integers(min_value=0, max_value=2**32 - 1), min_size=1, max_size=13),
        ),
        st.sampled_from(VALID_EXTRAS),
    )
)
def test_property_accepted_extra_has_only_approved_shape(value):
    try:
        result = gc.native_principals(
            {"trusted_extra_principals": [value], "worker_principals": []}
        )
    except ValueError:
        return
    assert result["trusted_extra_principals"] == [value]
    parts = value.split("-")
    assert parts[:2] == ["S", "1"]
    assert all(part.isascii() and part.isdecimal() and str(int(part)) == part for part in parts[2:])
    assert 1 <= len(parts[3:]) <= 15
    assert int(parts[2]) < 2**48 and all(int(part) < 2**32 for part in parts[3:])
    assert (parts[2:4] == ["5", "21"] and len(parts) == 8) or (
        parts[2:4] in (["5", "80"], ["15", "3"]) and len(parts) >= 5
    )
    assert value != native.TRUSTED_INSTALLER


@pytest.mark.parametrize("principal", ["S-1-5-12", "S-1-5-2", "S-1-5-32-546"])
def test_broad_extra_writer_cannot_authorize_native_launch(
    boundary, tmp_path, monkeypatch, principal
):
    original = boundary.descriptor
    monkeypatch.setattr(
        native,
        "windows_descriptor",
        lambda path: original(path) + (f"(A;;FA;;;{principal})" if path == boundary.cli else ""),
    )
    policy = {"trusted_extra_principals": [CAPABILITY, principal], "worker_principals": []}
    root = tmp_path / "project"
    root.mkdir()
    with pytest.raises(ValueError):
        native.cli_identity(root, str(boundary.cli), policy=policy)


@pytest.mark.parametrize("raw_sid", ["UNKNOWN", "ZZ", "S-1-5-4294967296", ""])
def test_unknown_allow_sid_refuses_descriptor(raw_sid):
    result = native.descriptor_problem(
        f"O:{HOST}D:(A;;FR;;;{raw_sid})", Path("component"), "file", {HOST}, set()
    )
    assert result is not None, f"unrecognized SID {raw_sid!r} accepted"


@pytest.mark.parametrize("raw_sid", MALFORMED_SIDS)
@pytest.mark.parametrize("flags", ["", "ID"])
def test_descriptor_malformed_effective_allow_refuses_even_when_allowlisted(raw_sid, flags):
    assert native.descriptor_problem(
        f"O:{HOST}D:(A;{flags};FR;;;{raw_sid})", Path("component"), "file", {HOST, raw_sid}, set()
    )


@pytest.mark.parametrize("raw_sid", MALFORMED_SIDS)
def test_descriptor_malformed_owner_refuses_even_when_allowlisted(raw_sid):
    assert native.descriptor_problem(
        f"O:{raw_sid}D:(A;;FR;;;{HOST})", Path("component"), "file", {HOST, raw_sid}, set()
    )


@pytest.mark.parametrize("raw_sid", [sid for sid in MALFORMED_SIDS if "\n" not in sid])
@pytest.mark.parametrize("kind,flags", [("D", ""), ("A", "IO"), ("A", "OICIIO")])
def test_descriptor_ignored_trustee_syntax_unchanged(raw_sid, kind, flags):
    assert (
        native.descriptor_problem(
            f"O:{HOST}D:({kind};{flags};FA;;;{raw_sid})", Path("component"), "file", {HOST}, set()
        )
        is None
    )


@pytest.mark.parametrize("alias,sid", list(native.SID_ALIASES.items()))
def test_descriptor_aliases_normalize_for_owner_and_effective_allow(alias, sid):
    assert gc._sid(sid, "alias target") == sid
    assert (
        native.descriptor_problem(
            f"O:{alias}D:(A;;FA;;;{alias})", Path("component"), "file", {sid}, set()
        )
        is None
    )
    assert (
        native.descriptor_problem(
            f"O:{alias}D:(A;;FA;;;{alias})", Path("component"), "file", {sid}, {sid}
        )
        is not None
    )


def test_descriptor_canonical_sid_with_maximum_authority_and_subauthorities():
    sid = "S-1-281474976710655-" + "-".join(["4294967295"] * 15)
    assert gc._sid(sid, "maximum canonical identity") == sid
    assert (
        native.descriptor_problem(
            f"O:{sid}D:(A;;FA;;;{sid})", Path("component"), "file", {sid}, set()
        )
        is None
    )
