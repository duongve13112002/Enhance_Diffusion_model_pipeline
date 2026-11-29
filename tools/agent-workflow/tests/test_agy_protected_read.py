"""The profile's read-only exception to the protected-name deny (`runtime.protected_read_allow`): agy's own skill
discovery reads `<worktree>/.agents/skills/*`. Only `read_file` inside the turn's own worktree may use it; writes, edits,
path-typed command arguments, every other protected name and every other worktree stay denied. Offline, no agy."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import unicodedata
from pathlib import Path

import agy_guard as guard
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_cli_worker_agy import agy
from test_cli_worker_agy import agy_world as agy_world

import agy_turn_check as tc

Denial = tc.Denial
SKILL = ".agents/skills/handoff-report/SKILL.md"


def evt(name, args):
    return {"toolCall": {"name": name, "args": args}}


def keys(w):
    schemas = w.ax["config"]["runtime"]["tool_schemas"]
    return {t: schemas[t]["path_key"] for t in ("read_file", "write_file", "edit_file")}


def read(w, path):
    return guard.decide(evt("read_file", {keys(w)["read_file"]: str(path)}), w.ax)


def denied_code(call):
    with pytest.raises(Denial) as caught:
        call()
    assert tc.classify(caught.value)[0] == "protected"
    return caught.value.code


def test_committed_profile_lists_only_the_skills_prefix_and_the_world_uses_it(agy_world):
    committed = json.loads(agy.CONFIG.read_text("utf-8"))["runtime"]
    assert committed["protected_read_allow"] == [".agents/skills"]
    assert agy_world.ax["config"]["runtime"]["protected_read_allow"] == [".agents/skills"]


@pytest.mark.parametrize(
    "spelling",
    [
        lambda w: str(w.cwd / SKILL),
        lambda w: (w.cwd / SKILL).as_posix(),
        lambda w: str(w.cwd) + "\\.agents\\skills\\config-audit\\SKILL.md",
        lambda w: str(w.cwd / ".agents/skills/a/b/references/c.md"),
    ],
)
def test_own_worktree_skill_reads_are_allowed(agy_world, spelling):
    assert read(agy_world, spelling(agy_world)) == {"decision": "allow"}


def test_ascii_case_variants_follow_the_real_folder(agy_world):
    # Windows resolves an existing folder to its on-disk case, so the grant compares exact parts afterwards; a
    # case-sensitive file system sees another (missing) folder and keeps the deny.
    w = agy_world
    real = w.cwd / SKILL
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_text("x", "utf-8")
    variant = w.cwd / ".AGENTS" / "Skills" / "handoff-report" / "SKILL.md"
    if os.name == "nt":
        assert read(w, variant) == {"decision": "allow"}
    else:
        assert denied_code(lambda: read(w, variant)) == "protected_name"
    assert read(w, real) == {"decision": "allow"}


# (ASCII letter it imitates, look-alike code points): casefold or NFKC maps them onto that letter or leaves them
# alone, while NTFS keeps each as a different folder name.
LOOKALIKES = {
    "s": (0x17F, 0xFF53),  # long s, full-width s
    "k": (0x212A, 0xFF4B),  # Kelvin sign, full-width k
    "i": (0x130, 0x131, 0xFF49),  # dotted capital I, dotless i, full-width i
    "a": (0xFF41,),  # full-width a
}
BASE = ".agents/skills/handoff-report/SKILL.md"
VARIANTS = sorted(
    {
        BASE[:i] + chr(code) + BASE[i + 1 :]
        for letter, codes in LOOKALIKES.items()
        for i, ch in enumerate(BASE[:14])  # the two prefix parts only
        if ch == letter
        for code in codes
    }
)


def test_look_alike_variants_cover_every_prefix_letter():
    assert len(VARIANTS) >= 12 and all(v != BASE for v in VARIANTS)


@pytest.mark.parametrize("rel", VARIANTS)
def test_look_alike_prefix_parts_are_other_folders_and_stay_denied(agy_world, rel):
    w = agy_world
    assert denied_code(lambda: read(w, w.cwd / rel)) == "protected_name"
    # The ligature spelling (U+FB06 is "st") is no exact prefix part either.
    ligature = ".agents/" + chr(0xFB06) + "ills/x/a.md"
    assert denied_code(lambda: read(w, w.cwd / ligature)) == "protected_name"


def test_a_look_alike_of_the_worktree_folder_is_another_worktree(agy_world):
    w = agy_world
    name = w.cwd.name
    swaps = {"k": 0x212A, "s": 0x17F, "i": 0x131, "e": 0xFF45}
    letter = next(c for c in name.lower() if c in swaps)
    other = w.cwd.parent / name.lower().replace(letter, chr(swaps[letter]), 1)
    assert other.name != name
    assert denied_code(lambda: read(w, other / SKILL)) == "protected_name"


@pytest.mark.parametrize(
    "rel",
    [
        ".agents/hooks.json",
        ".agents/ORCHESTRATION.md",
        ".agents/registry.json",
        ".agents/log.md",
        ".agents/skills",  # the folder itself, not a file below it
        ".agents/skills-x/a.md",  # a longer name, not the prefix
        ".agents/skill/a.md",
        ".agents/skills/.git/config",  # another protected part below the prefix
        ".agents/skills/x/.secrets/k",
        "sub/.agents/skills/x/SKILL.md",  # not directly below the worktree
        ".git/config",
        ".secrets/x",
        ".claude/x",
        ".gemini/x",
        ".codex/x",
        ".venv/pyvenv.cfg",
    ],
)
def test_everything_else_protected_stays_denied_for_reads(agy_world, rel):
    assert denied_code(lambda: read(agy_world, agy_world.cwd / rel)) == "protected_name"


@pytest.mark.parametrize(
    "spelling",
    [
        lambda w: str(w.cwd) + "\\.\uff41gents\\hooks.json",  # full-width letter in the folder name
        lambda w: str(w.cwd) + "\\\uff0eagents\\hooks.json",  # full-width dot
        lambda w: str(w.cwd) + "\\.AGENTS\\HOOKS.JSON",
        lambda w: str(w.cwd) + "\\.agents.\\skills\\x.md",  # trailing dot
        lambda w: str(w.cwd) + "\\.agents \\skills\\x.md",  # trailing space
        lambda w: str(w.cwd) + "\\.agents\\skills\\..\\hooks.json",
        lambda w: str(w.cwd) + "\\.agents\\.\\skills\\x.md",
        lambda w: str(w.cwd) + "\\.agents\\skills\\..\\..\\.git\\config",
    ],
)
def test_spelling_variants_never_widen_the_exception(agy_world, spelling):
    assert denied_code(lambda: read(agy_world, spelling(agy_world))) in {
        "protected_name",
        "ambiguous_path",
    }


def test_other_worktrees_and_the_root_are_not_the_turns_own_worktree(agy_world):
    w = agy_world
    root = Path(w.ax["root"])
    for other in (
        root / SKILL,  # the canonical checkout
        root / ".tmp" / "worktrees" / "sibling" / SKILL,  # a sibling worktree under the root
        w.cwd.parent / "sibling" / SKILL,
        w.cwd.parent / SKILL,  # the parent of the worktree
    ):
        if other.parent == w.cwd:
            continue
        assert denied_code(lambda other=other: read(w, other)) == "protected_name"


def test_writes_and_edits_of_the_same_file_stay_protected(agy_world):
    w = agy_world
    target = str(w.cwd / SKILL)
    k = keys(w)
    write = {
        k["write_file"]: target,
        **{
            a: "x"
            for a in w.ax["config"]["runtime"]["tool_schemas"]["write_file"]["optional"]
            if a != "Overwrite"
        },
    }
    for name, args in (
        ("write_file", write),
        ("edit_file", {k["edit_file"]: target}),
    ):
        schema = w.ax["config"]["runtime"]["tool_schemas"][name]
        args = {
            a: v for a, v in args.items() if a in set(schema["required"]) | set(schema["optional"])
        }
        args.update({a: "x" for a in schema["required"] if a not in args})
        assert (
            denied_code(lambda name=name, args=args: guard.decide(evt(name, args), w.ax))
            == "protected_name"
        )
    assert denied_code(lambda: guard.path_target(target, w.ax, True)) == "protected_name"
    # The keyword alone never turns a write into a read exception.
    assert (
        denied_code(lambda: guard.path_target(target, w.ax, True, allow_protected_read=True))
        == "protected_name"
    )


def test_a_path_typed_command_argument_stays_strict(agy_world):
    w = agy_world
    schema = w.ax["config"]["runtime"]["tool_schemas"]["run_command"]
    schema["optional"].append("Cwd")
    schema["types"]["Cwd"] = "path"
    call = evt("run_command", {"CommandLine": "echo x", "Cwd": str(w.cwd / ".agents/skills/x")})
    assert denied_code(lambda: guard.decide(call, w.ax)) == "protected_name"


def test_an_empty_list_restores_the_old_behaviour(agy_world):
    agy_world.ax["config"]["runtime"]["protected_read_allow"] = []
    assert denied_code(lambda: read(agy_world, agy_world.cwd / SKILL)) == "protected_name"


def test_a_non_default_list_allows_its_own_prefixes_only(agy_world):
    w = agy_world
    w.ax["config"]["runtime"]["protected_read_allow"] = [".agents/workflows", ".agents/skills/deep"]
    assert read(w, w.cwd / ".agents/workflows/a.md") == {"decision": "allow"}
    assert read(w, w.cwd / ".agents/skills/deep/a.md") == {"decision": "allow"}
    for rel in (SKILL, ".agents/skills/deeper/a.md", ".agents/skills/deep"):
        assert denied_code(lambda rel=rel: read(w, w.cwd / rel)) == "protected_name"


@pytest.mark.skipif(not hasattr(Path, "symlink_to"), reason="no symlinks")
def test_a_link_inside_the_skills_tree_is_refused(agy_world):
    w = agy_world
    outside = w.cwd.parent / "outside-target"
    outside.mkdir(exist_ok=True)
    (outside / "a.md").write_text("x", "utf-8")
    folder = w.cwd / ".agents" / "skills"
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / "link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks are not available here")
    with pytest.raises(Denial) as caught:
        read(w, folder / "link" / "a.md")
    assert caught.value.code == "link"


def junction(link: Path, target: Path) -> None:
    """Create a directory junction (Windows `mklink /J`, no privilege needed); skip where it is unavailable."""
    if os.name != "nt":
        pytest.skip("junctions exist on Windows only")
    done = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False
    )
    if done.returncode != 0:
        pytest.skip("junction creation is not available here")


def test_a_junction_inside_or_at_the_skills_prefix_is_refused(agy_world):
    w = agy_world
    outside = w.cwd.parent / "outside-junction"
    outside.mkdir(exist_ok=True)
    (outside / "a.md").write_text("x", "utf-8")
    skills = w.cwd / ".agents" / "skills"
    skills.mkdir(parents=True, exist_ok=True)
    junction(skills / "jn", outside)  # a junction below the prefix
    for target in (skills / "jn" / "a.md", skills / "jn"):
        assert denied_code(lambda target=target: read(w, target)) == "link"
    # The prefix folder itself replaced by a junction grants nothing either.
    other = w.cwd / ".agents" / "other"
    other.mkdir()
    (other / "b.md").write_text("x", "utf-8")
    (skills / "jn").rmdir()
    skills.rmdir()
    junction(skills, other)
    try:
        assert denied_code(lambda: read(w, skills / "b.md")) in {"link", "protected_name"}
    finally:
        skills.rmdir()  # removes the junction only, never the target


def test_a_hard_linked_skill_file_is_refused(agy_world):
    w = agy_world
    real = w.cwd / ".agents" / "skills" / "x" / "a.md"
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_text("x", "utf-8")
    assert read(w, real) == {"decision": "allow"}
    try:
        os.link(real, real.with_name("b.md"))
    except OSError:
        pytest.skip("hard links are not available here")
    for name in ("a.md", "b.md"):
        assert denied_code(lambda name=name: read(w, real.with_name(name))) == "hard_link"


SEGMENTS = st.sampled_from(
    [
        "a",
        ".agents",
        ".AGENTS",
        "skills",
        "Skills",
        "skills-x",
        "x.md",
        ".git",
        ".secrets",
        "hooks.json",
        chr(0x17F) + "kills",
        "s" + chr(0x212A) + "ills",
        chr(0xFF53) + "kills",
        chr(0x130) + "gents",
        ".agent" + chr(0x17F),
        chr(0xFF0E) + "agents",
    ]
)


@settings(
    suppress_health_check=[HealthCheck.function_scoped_fixture], max_examples=120, deadline=None
)
@given(segments=st.lists(SEGMENTS, min_size=1, max_size=5))
def test_property_read_exception_matches_the_prefix_oracle(agy_world, segments):
    w = agy_world
    raw = str(w.cwd) + "/" + "/".join(segments)
    # Oracle: the deny side folds wide (NFKC + casefold), the allow side needs the exact prefix parts.
    protected = [unicodedata.normalize("NFKC", s).casefold() in agy.PROTECTED for s in segments]
    expect_allow = (
        len(segments) >= 3 and segments[:2] == [".agents", "skills"] and not any(protected[2:])
    )
    if expect_allow:
        assert guard.path_target(raw, w.ax, False, allow_protected_read=True).is_relative_to(
            w.cwd.resolve()
        )
    elif any(protected):
        assert (
            denied_code(lambda: guard.path_target(raw, w.ax, False, allow_protected_read=True))
            == "protected_name"
        )
    # Without the keyword nothing protected is ever allowed, writes included.
    if any(protected):
        for write in (False, True):
            assert (
                denied_code(lambda write=write: guard.path_target(raw, w.ax, write))
                == "protected_name"
            )


# --- the profile field -----------------------------------------------------------------------------------------------------


def runtime_of(world):
    return copy.deepcopy(world.ax["config"]["runtime"])


def test_valid_lists_pass_and_an_override_is_kept(agy_world):
    for value in ([], [".agents/skills"], [".agents/workflows", ".agents/skills/deep"]):
        rt = runtime_of(agy_world)
        rt["protected_read_allow"] = value
        assert agy.validate_runtime(rt)["protected_read_allow"] == value


@pytest.mark.parametrize(
    "value",
    [
        ".agents/skills",  # not a list
        None,
        [5],
        [""],
        [" "],
        [".agents"],  # a bare protected name
        ["skills"],
        ["/abs/skills"],
        ["C:/x/skills"],
        [".agents\\skills"],
        [".agents/../skills"],
        [".agents/./skills"],
        [".agents//skills"],
        [".agents/skills."],
        [".agents/~skills"],
        [".agents/skills", ".agents/skills"],
        [".agents/skills", ".AGENTS/Skills"],  # duplicate in comparison form
        [".secrets/x"],
        [".git/hooks"],
        [".claude/skills"],
        [".codex/skills"],
        [".gemini/skills"],
        [".venv/x"],
        [".agents/.git"],
        [".agents/.SECRETS/x"],
        ["<measured>/x"],
    ],
)
def test_invalid_read_lists_are_refused(agy_world, value):
    rt = runtime_of(agy_world)
    rt["protected_read_allow"] = value
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_a_missing_read_list_is_refused(agy_world):
    rt = runtime_of(agy_world)
    del rt["protected_read_allow"]
    with pytest.raises(ValueError):
        agy.validate_runtime(rt)


def test_protected_names_are_unchanged_and_the_refused_roots_are_protected():
    assert frozenset(agy.PROTECTED) == tc.PROTECTED_NAMES
    assert frozenset(agy.PROTECTED) - {".agents"} == agy.READ_EXCEPTION_REFUSED
    assert ".agents" in agy.PROTECTED and ".agents" not in agy.READ_EXCEPTION_REFUSED


# --- the two layers on their own (each must hold without the other) -------------------------------------------------------------

LONG_S = chr(0x17F)
BASES = [(("C:\\", "w", ".agents", "skills"), 2)]


def test_ascii_parts_fold_ascii_only():
    assert guard.ascii_parts("C:\\W/.AGENTS//Skills") == ["c:", "w", ".agents", "skills"]
    assert guard.ascii_parts(f"C:/{LONG_S}kills") == ["c:", LONG_S + "kills"]
    assert guard.ascii_parts("C:/" + chr(0x212A)) == ["c:", chr(0x212A)]


def test_the_lexical_gate_needs_the_worktree_the_prefix_and_depth():
    cwd, prefix = [["c:", "w"]], [[".agents", "skills"]]
    assert guard.exempt_span(["c:", "w", ".agents", "skills", "a"], cwd, prefix) == range(2, 4)
    for parts in (
        ["c:", "w", ".agents", "skills"],  # the folder itself
        ["c:", "v", ".agents", "skills", "a"],  # another worktree
        ["c:", "w", "x", ".agents", "skills", "a"],  # not directly below
        ["c:", "w", ".agents", LONG_S + "kills", "a"],  # look-alike
        ["c:", ".agents", "skills", "a"],
    ):
        assert guard.exempt_span(parts, cwd, prefix) == range(0)


def test_the_resolved_grant_is_exact_and_strictly_below():
    ok = ("C:\\", "w", ".agents", "skills", "x", "a.md")
    assert guard.resolved_exempt(ok, BASES) == range(2, 4)
    for target in (
        ("C:\\", "w", ".agents", "skills"),  # the folder itself
        ("C:\\", "w", ".AGENTS", "skills", "a"),  # case differs from the on-disk folder
        ("C:\\", "w", ".agents", LONG_S + "kills", "a"),  # look-alike
        ("C:\\", "w", ".agents", "s" + chr(0x212A) + "ills", "a"),
        ("C:\\", "v", ".agents", "skills", "a"),  # another worktree
        ("C:\\", "w" + chr(0x212A), ".agents", "skills", "a"),  # look-alike worktree folder
    ):
        assert guard.resolved_exempt(target, BASES) == range(0)
    assert guard.resolved_exempt(ok, []) == range(0)


def test_a_redirected_prefix_folder_yields_no_base(agy_world, monkeypatch):
    w = agy_world
    assert [n for _, n in guard.read_bases(w.ax)] == [2]
    real = Path.resolve
    redirected = (w.cwd / ".agents" / "skills").parts

    def fake(self, strict=False):
        if self.parts == redirected:
            return w.cwd / ".agents" / "elsewhere"  # same depth, another name
        return real(self, strict)

    monkeypatch.setattr(Path, "resolve", fake)
    assert guard.read_bases(w.ax) == []
    assert denied_code(lambda: read(w, w.cwd / SKILL)) == "protected_name"


def test_the_resolved_stage_never_grants_a_write(agy_world):
    w = agy_world
    target = w.cwd / SKILL
    # Layer two alone: skip the lexical gate, so only the resolved comparison could grant.
    assert guard.resolved_exempt(target.parts, guard.read_bases(w.ax)) != range(0)
    assert denied_code(lambda: guard.path_target(str(target), w.ax, True)) == "protected_name"


def test_the_resolved_target_is_rechecked_after_the_raw_text(agy_world, monkeypatch):
    # Labelled double: a path whose text is an exempt skill file but which resolves elsewhere (a link the link scan
    # missed) is still judged on the resolved target.
    w = agy_world
    raw = w.cwd / SKILL
    real = Path.resolve

    def fake(self, strict=False):
        return w.cwd / ".git" / "config" if self == raw else real(self, strict)

    monkeypatch.setattr(Path, "resolve", fake)
    with pytest.raises(Denial) as caught:
        guard.path_target(str(raw), w.ax, False, allow_protected_read=True)
    assert caught.value.code == "protected_name" and "resolved" in str(caught.value)
