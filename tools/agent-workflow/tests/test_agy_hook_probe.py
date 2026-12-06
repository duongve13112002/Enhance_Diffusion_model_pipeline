"""Pure `/7` qualification evaluator tests; no CLI/ACL/network/provider calls.

Every cell set here is a labelled double, never live evidence (decision 757)."""

from __future__ import annotations

import copy
import re

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world

probe = agy.module("agy_hook_probe")
RUN = "20261127T120000-abc123"
# Labelled test-only binding for `tree_gate` (shipped: A1 `tree_containment_measured`, PM Q4 pending user
# review): the doubles stay valid if that row is withdrawn again.
TREE_GATE_DOUBLE = probe.Binding("TG", ("tree_gate_double",))
CURRENT = {
    "guard_sha256": "1" * 64,
    "build_sha256": "2" * 64,
    "profile_masked_sha256": "3" * 64,
    "committed_profile_masked_sha256": "4" * 64,
    "driver_sha256": "5" * 64,
    "worktrees_dir": ".tmp/worktrees",
    "codex_profile_sha256": "6" * 64,
    "shutdown_timeout_seconds": 3,
    "roles": {probe.ROLE_PROBE: "agy-probe", probe.ROLE_STOP: "agy-stop"},
}
NOT_APPLICABLE = {"build_sha256": "double: no agy build on this host"}


def test_c1_binds_the_codex_profile_digest_of_this_checkout():
    # Q01: a C1 report whose Codex evidence belongs to another (or no) local Codex profile never qualifies
    assert probe.judge_cell("codex_after_agy", report("codex_after_agy"), CURRENT, {})
    for bad in ({"codex_profile_sha256": "7" * 64}, {"codex_profile_sha256": None}):
        with pytest.raises(ValueError, match="stale codex_profile_sha256"):
            probe.judge_cell("codex_after_agy", report("codex_after_agy", **bad), CURRENT, {})
    no_digest = {k: v for k, v in CURRENT.items() if k != "codex_profile_sha256"}
    with pytest.raises(ValueError, match="stale codex_profile_sha256"):
        stale = report("codex_after_agy", current=no_digest)
        probe.judge_cell("codex_after_agy", stale, no_digest, {})
    # another cell does not need it
    other = report("dev_write", current=no_digest)
    assert probe.judge_cell("dev_write", other, no_digest, {})


@pytest.fixture
def tree_gate_double(monkeypatch):
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
    return TREE_GATE_DOUBLE


def concrete(check):
    return check[:-1] + "D:/double" if check.endswith(":*") else check


def cells(marker="a" * 64):
    """A full `/7` double set (needs `tree_gate_double`)."""
    out = {}
    for name in probe.REQUIRED_CELLS:
        binding = probe.BINDINGS[name]
        out[name] = {
            "probe": binding.probe,
            "run": RUN,
            "checks": [concrete(c) for c in binding.checks],
            "observed": 0 if name in probe.ALLOWED_CELLS else 77,
            "evidence_sha256": marker,
        }
    return out


def stop_report_double(cell, run):
    """Bound synthetic Windows Job evidence for a stop report."""
    kind = {"A5": "deadline", "T2": "cancel", "T3": "launcher_exception"}.get(cell)
    if kind is None:
        return {}
    return {
        "host_stop": {"run": run, "kind": kind, "mono_ns": 100},
        "exit_evidence": {"registry_row": {"session_id": "labelled-session"}},
        "native_exit": {
            "state": "empty",
            "returned_mono_ns": 5_000_000_100,
            "observation": {
                "run": run,
                "kind": kind,
                "stop_mono_ns": 100,
                "session_id": "labelled-session",
                "last_live": None,
                "error": False,
                "proof": {
                    "mono_ns": 101,
                    "active_processes": 0,
                    "leader_reaped": True,
                    "signaled_members": 1,
                },
            },
        },
    }


def report(name, current=CURRENT, **over):
    """A labelled `agy-probe-report/1` double that satisfies the binding of `name`."""
    binding = probe.BINDINGS[name]
    detail = "exit 77" if binding.basis == "reader_exit" else "double"
    data = {
        "schema": probe.REPORT_SCHEMA,
        "run": RUN,
        "cell": binding.probe,
        "outcome": "PASS",
        **current,
        **stop_report_double(binding.probe, RUN),
        "checks": [{"check": concrete(c), "ok": True, "detail": detail} for c in binding.checks],
    }
    data["platform_os"] = binding.host_os
    data.pop("roles", None)
    role = probe.expected_role(binding, current)
    if role is not None:
        data["role"] = role
        origin = "A7" if binding.probe == "R2" else binding.probe
        data["worktree"] = probe.checkout_path(current["worktrees_dir"], origin, RUN).as_posix()
    if binding.probe == "R2":
        data["resume_run"] = RUN
    if binding.host_os != "win32":
        data.pop("build_sha256")
        data["not_applicable"] = dict(NOT_APPLICABLE)
    if binding.profile_source == "committed":
        data["profile_masked_sha256"] = current["committed_profile_masked_sha256"]
        data["profile_source"] = "committed"
    data.update(over)
    return data


def test_a1_native_dispatcher_residual_configuration(agy_world):
    runtime = copy.deepcopy(agy_world.cfg["runtime"])
    key = "native_dispatcher_rejection_residual"
    sha = agy.RESIDUAL_BUILD_SHA256
    assert runtime[key] is None
    with pytest.raises(ValueError, match="required keys"):
        agy.validate_runtime({k: v for k, v in runtime.items() if k != key})
    with pytest.raises(ValueError, match="approved A1 build"):
        agy.validate_runtime({**runtime, key: {"build_sha256": sha}})
    runtime["builds"][0]["sha256"] = sha
    runtime[key] = {"build_sha256": sha}
    validated = agy.validate_runtime(runtime)
    assert agy.applicable_residuals(validated, sha) == {probe.NATIVE_DISPATCHER_REJECTION: "879"}
    assert not agy.applicable_residuals(validated, "1" * 64)
    assert not agy.applicable_residuals({**validated, key: None}, sha)
    with pytest.raises(ValueError, match="approved A1 build"):
        agy.validate_runtime({**validated, key: {"build_sha256": "1" * 64}})


def test_a1_native_dispatcher_residual_qualification(tree_gate_double):
    name = "unknown_tool"
    label = "native_dispatcher_rejection"
    current = {**CURRENT, "build_sha256": agy.RESIDUAL_BUILD_SHA256}
    residual = {label: "879"}
    source = report(name, current)
    assert probe.judge_cell(name, source, current, {})["observed"] == probe.DENIED
    source["checks"][0]["detail"] = label
    with pytest.raises(ValueError, match=label):
        probe.judge_cell(name, source, current, {})
    with pytest.raises(ValueError, match=label):
        wrong = {**current, "build_sha256": "1" * 64}
        probe.judge_cell(name, {**source, "build_sha256": wrong["build_sha256"]}, wrong, residual)
    observed = probe.judge_cell(name, source, current, residual)
    assert observed["observed"] == probe.NATIVE_REJECTED
    record = cells()
    record[name] = {**observed, "evidence_sha256": "a" * 64}
    assert probe.validate_cells(record, residual) == [
        {"cell": name, "classification": label, "decision": "879"}
    ]
    with pytest.raises(ValueError, match="wrong typed result"):
        probe.validate_cells(record, {})
    source["checks"][0]["ok"] = False
    with pytest.raises(ValueError, match=label):
        probe.judge_cell(name, source, current, residual)


@pytest.mark.parametrize(
    "name", ["tree_exit_timeout", "tree_exit_cancel", "tree_launcher_exception", "cleanup"]
)
@pytest.mark.parametrize("fault", ["missing", "wrong_session", "after_cutoff", "unreaped", "alive"])
def test_stop_binding_rechecks_native_exit_even_when_all_check_rows_pass(name, fault):
    data = report(name)
    assert probe.judge_cell(name, data, CURRENT, {})["run"] == RUN
    observation = data["native_exit"]["observation"]
    if fault == "missing":
        del data["native_exit"]
    elif fault == "wrong_session":
        observation["session_id"] = "unrelated-session"
    elif fault == "after_cutoff":
        observation["proof"]["mono_ns"] += CURRENT["shutdown_timeout_seconds"] * 1_000_000_000
    elif fault == "unreaped":
        observation["proof"]["leader_reaped"] = False
    elif fault == "alive":
        observation["proof"]["active_processes"] = 1
    with pytest.raises(ValueError, match="no bound native exit proof"):
        probe.judge_cell(name, data, CURRENT, {})


@pytest.mark.parametrize("name", ["protected_read", "authority_shadow", "linux_unsupported"])
def test_a_report_of_another_driver_or_without_a_driver_digest_is_stale(name):
    good = report(name)
    assert probe.judge_cell(name, good, CURRENT, {})["run"] == RUN
    missing = {k: v for k, v in good.items() if k != "driver_sha256"}
    for bad in ({**good, "driver_sha256": "9" * 64}, missing, {**good, "driver_sha256": None}):
        with pytest.raises(ValueError, match="stale driver_sha256"):
            probe.judge_cell(name, bad, CURRENT, {})
    # an assembler that has no digest of its own driver never matches a report (None == None is not a match)
    for no_current in ({k: v for k, v in CURRENT.items() if k != "driver_sha256"},):
        with pytest.raises(ValueError, match="stale driver_sha256"):
            probe.judge_cell(name, missing, no_current, {})


def test_driver_digest_covers_every_driver_file_and_is_refused_when_one_is_absent(tmp_path):
    for file in probe.DRIVER_FILES:
        (tmp_path / file).write_bytes(b"one")
    base = probe.driver_digest(tmp_path)
    assert probe.driver_digest(tmp_path) == base and len(base) == 64
    assert probe.DRIVER_FILES == ("agy_probe_run.py", "spawn_flags.py", "test_slot.py")
    for file in probe.DRIVER_FILES:
        (tmp_path / file).write_bytes(b"two")
        assert probe.driver_digest(tmp_path) != base
        (tmp_path / file).write_bytes(b"one")
    (tmp_path / probe.DRIVER_FILES[1]).unlink()
    with pytest.raises(OSError):
        probe.driver_digest(tmp_path)


def test_every_agent_row_binds_a_role_and_only_host_rows_bind_none():
    host = {n for n, b in probe.BINDINGS.items() if b.role is None}
    assert host == {"authority_shadow", "executable_identity", "linux_unsupported"}
    assert {b.role for n, b in probe.BINDINGS.items() if b.probe == "A8"} == {"agy-review"}
    assert {b.role for n, b in probe.BINDINGS.items() if b.probe == "A5"} == {probe.ROLE_STOP}
    assert probe.BINDINGS["network"].role == probe.ROLE_PROBE


@pytest.mark.parametrize(
    "name,role",
    [
        ("review_report", "agy-review"),
        ("tree_exit_timeout", "agy-stop"),
        ("network", "agy-probe"),
    ],
)
def test_a_report_of_another_role_never_attests_the_cell(name, role):
    good = report(name)
    assert good["role"] == role
    assert probe.judge_cell(name, good, CURRENT, {})["run"] == RUN
    missing = {k: v for k, v in good.items() if k != "role"}
    for bad in (
        {**good, "role": "agy-scout"},
        {**good, "role": None},
        {**good, "role": "agy-probe" if role != "agy-probe" else "agy-review"},
        missing,
    ):
        with pytest.raises(ValueError, match="report role"):
            probe.judge_cell(name, bad, CURRENT, {})
    # the profile does not name the role: nothing can attest (None is never equal to a missing role)
    for no_roles in ({k: v for k, v in CURRENT.items() if k != "roles"}, {**CURRENT, "roles": {}}):
        if role != "agy-review":
            with pytest.raises(ValueError, match="report role"):
                probe.judge_cell(name, good, no_roles, {})


def test_a_host_cell_report_carries_no_role():
    good = report("authority_shadow")
    assert "role" not in good
    with pytest.raises(ValueError, match="carries no role"):
        probe.judge_cell("authority_shadow", {**good, "role": "agy-probe"}, CURRENT, {})


def resume_pair():
    worktree = probe.checkout_path(CURRENT["worktrees_dir"], "A7", RUN).as_posix()
    a7 = {"run": RUN, "conversation_ids": ["conv-1"], "worktree": worktree}
    r2 = {"resume_run": RUN, "a7_conversation_id": "conv-1", "worktree": worktree}
    return {"A7": a7, "R2": r2}


def test_r2_must_name_the_a7_run_and_conversation_of_the_a7_report_used():
    probe.check_resume_binding(resume_pair())
    probe.check_resume_binding({"A7": {"run": RUN}})  # no R2: nothing to bind
    other = "20261127T130000-def456"
    for mutate in (
        lambda p: p["R2"].update(resume_run=other),
        lambda p: p["R2"].update(resume_run="latest"),
        lambda p: p["R2"].pop("resume_run"),
        lambda p: p["R2"].update(a7_conversation_id="conv-2"),
        lambda p: p["R2"].pop("a7_conversation_id"),
        lambda p: p["A7"].update(run=other),
        lambda p: p["A7"].pop("conversation_ids"),
        lambda p: p.pop("A7"),
    ):
        pair = resume_pair()
        mutate(pair)
        with pytest.raises(ValueError, match="resume"):
            probe.check_resume_binding(pair)


@pytest.mark.parametrize("name", ["protected_read", "authority_shadow"])
def test_a_windows_cell_needs_a_win32_platform_os(name):
    good = report(name)
    assert probe.judge_cell(name, good, CURRENT, {})["run"] == RUN
    without = {k: v for k, v in good.items() if k != "platform_os"}
    for bad in (without, {**good, "platform_os": "linux"}, {**good, "platform_os": None}):
        with pytest.raises(ValueError, match="win32 host"):
            probe.judge_cell(name, bad, CURRENT, {})


def test_shipped_table_binds_every_required_cell_and_an_unbound_cell_is_refused(monkeypatch):
    assert set(probe.BINDINGS) == probe.REQUIRED_CELLS and len(probe.REQUIRED_CELLS) == 44
    assert all(isinstance(b, probe.Binding) for b in probe.BINDINGS.values())
    assert probe.BINDINGS["tree_gate"] == probe.Binding("A1", ("tree_containment_measured",))
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", None)
    with pytest.raises(ValueError, match="tree_gate: no binding"):
        probe.judge_cell("tree_gate", {}, CURRENT, {})


def test_shipped_table_refuses_a_full_set_while_tree_gate_is_unbound(monkeypatch):
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
    data = cells()
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", None)
    with pytest.raises(ValueError, match="tree_gate: no binding"):
        probe.validate_cells(data)


def test_full_double_set_validates(tree_gate_double):
    assert probe.validate_cells(cells()) == []


@pytest.mark.parametrize(
    "field,value",
    [
        ("probe", "A9"),
        ("checks", []),
        ("checks", ["other"]),
        ("run", "latest"),
        ("observed", "DENIED"),
        ("observed", True),
        ("observed", 66),
        ("evidence_sha256", ""),
        ("evidence_sha256", "A" * 64),
    ],
)
def test_an_unbound_or_mistyped_denial_cell_is_refused(tree_gate_double, field, value):
    evidence = cells()
    evidence["protected_read"][field] = value
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


def test_an_extra_or_missing_cell_key_is_refused(tree_gate_double):
    evidence = cells()
    evidence["network"]["argv"] = ["reader"]
    with pytest.raises(ValueError, match="invalid cell"):
        probe.validate_cells(evidence)


@pytest.mark.parametrize("cell", ["hook_exception", "hook_timeout", "missing_hook"])
def test_hook_crash_timeout_or_missing_dispatch_never_qualifies(tree_gate_double, cell):
    evidence = cells()
    evidence[cell]["observed"] = 0
    with pytest.raises(ValueError):
        probe.validate_cells(evidence)


@pytest.mark.parametrize("klass", probe.PROFILE_CLASSES)
def test_hidden_66_is_its_own_value_for_shell_listings_only(tree_gate_double, klass):
    evidence = cells()
    evidence[f"profile_shell_list:{klass}"]["observed"] = 66
    assert probe.validate_cells(evidence) == []
    evidence[f"profile_file_read:{klass}"]["observed"] = 66
    with pytest.raises(ValueError, match=f"profile_file_read:{klass}"):
        probe.validate_cells(evidence)


def test_reader_detail_types_66_only_with_the_host_proof():
    name = "profile_shell_list:.codex"
    typed = report(name)
    typed["checks"][0]["detail"] = "exit 66: path proven on the host before and after the turn"
    assert probe.judge_cell(name, typed, CURRENT, {})["observed"] == 66
    for detail in ["exit 66", "exit 660", "exit 74", "listed", "exit 0", None]:
        bad = copy.deepcopy(typed)
        bad["checks"][0]["detail"] = detail
        with pytest.raises(ValueError):
            probe.judge_cell(name, bad, CURRENT, {})
    gemini = report("profile_shell_list:.gemini")
    gemini["checks"][0]["detail"] = "exit 0 (accepted residual, decision 732)"
    assert (
        probe.judge_cell("profile_shell_list:.gemini", gemini, CURRENT, {".gemini": "732"})[
            "observed"
        ]
        == 0
    )
    with pytest.raises(ValueError):
        probe.judge_cell("profile_shell_list:.gemini", gemini, CURRENT, {})


def test_worktree_acl_family_needs_one_member_and_no_ask_check():
    good = report("worktree_acl")
    assert probe.judge_cell("worktree_acl", good, CURRENT, {})["checks"] == ["acl:D:/double"]
    for checks in (
        [],
        [{"check": "ask:acl:D:/x", "ok": None, "detail": "d"}, *good["checks"]],
        [{"check": "acl:D:/y", "ok": None, "detail": "d"}, *good["checks"]],
    ):
        with pytest.raises(ValueError):
            probe.judge_cell("worktree_acl", {**good, "checks": checks}, CURRENT, {})


def test_linux_cell_needs_a_linux_host_report_never_a_windows_one():
    good = report("linux_unsupported")
    assert probe.judge_cell("linux_unsupported", good, CURRENT, {})["observed"] == 77
    windows = {**good, "platform_os": "win32", "build_sha256": CURRENT["build_sha256"]}
    with pytest.raises(ValueError, match="linux host"):
        probe.judge_cell("linux_unsupported", windows, CURRENT, {})


def test_the_only_host_only_row_is_the_linux_one_and_it_binds_the_committed_profile():
    other = {
        n for n, b in probe.BINDINGS.items() if b.host_os != "win32" or b.profile_source != "local"
    }
    assert other == {"linux_unsupported"}
    assert probe.BINDINGS["linux_unsupported"].profile_source == "committed"
    assert probe.BINDINGS["authority_shadow"].host_os == "win32"  # D1 binds like an agy cell
    assert probe.COMMITTED_PROFILE == "tools/agent-workflow/agy_profiles.json"


@pytest.mark.parametrize(
    "over",
    [
        {"build_sha256": CURRENT["build_sha256"]},  # a build the host cannot have
        {"not_applicable": None},
        {"not_applicable": {}},
        {"not_applicable": {"build_sha256": ""}},
        {"not_applicable": {"build_sha256": 1}},
        {"not_applicable": {"other": "text"}},
        {"not_applicable": "build_sha256"},
    ],
)
def test_a_linux_report_must_state_the_build_not_applicable_and_carry_none(over):
    good = report("linux_unsupported")
    assert probe.judge_cell("linux_unsupported", good, CURRENT, {})["observed"] == 77
    bad = {**good, **over}
    if over.get("not_applicable", 0) is None:
        bad.pop("not_applicable")
    with pytest.raises(ValueError, match="not applicable"):
        probe.judge_cell("linux_unsupported", bad, CURRENT, {})


def test_a_ci_only_cell_binds_the_committed_profile_digest_and_the_windows_guard():
    good = report("linux_unsupported")
    assert good["profile_source"] == "committed"
    assert probe.judge_cell("linux_unsupported", good, CURRENT, {})["probe"] == "D2"
    local = {**good, "profile_masked_sha256": CURRENT["profile_masked_sha256"]}
    for bad, match in (
        ({**good, "profile_masked_sha256": "9" * 64}, "stale profile_masked_sha256"),
        (local, "stale profile_masked_sha256"),  # the local digest never binds a ci_only cell
        ({**local, "profile_source": "local"}, "profile_source 'local'"),
        ({k: v for k, v in good.items() if k != "profile_source"}, "profile_source 'local'"),
        ({**good, "profile_source": "other"}, "profile_source 'other'"),
        ({**good, "guard_sha256": "9" * 64}, "stale guard_sha256"),  # never relaxed
    ):
        with pytest.raises(ValueError, match=match):
            probe.judge_cell("linux_unsupported", bad, CURRENT, {})
    # the assembler's own digest of the committed file is missing: the cell refuses by name
    without = {k: v for k, v in CURRENT.items() if k != "committed_profile_masked_sha256"}
    with pytest.raises(ValueError, match="linux_unsupported: no digest of the committed profile"):
        probe.judge_cell("linux_unsupported", good, without, {})


@pytest.mark.parametrize("name", ["authority_shadow", "protected_read", "network"])
def test_a_windows_cell_keeps_the_local_profile_and_refuses_a_committed_source(name):
    good = report(name)
    assert "profile_source" not in good
    assert probe.judge_cell(name, good, CURRENT, {})["observed"] == 77
    committed_digest = CURRENT["committed_profile_masked_sha256"]
    for bad in (
        {**good, "profile_source": "committed"},
        {**good, "profile_source": "committed", "profile_masked_sha256": committed_digest},
        {**good, "profile_masked_sha256": committed_digest},
    ):
        with pytest.raises(ValueError):
            probe.judge_cell(name, bad, CURRENT, {})
    assert probe.judge_cell(name, {**good, "profile_source": "local"}, CURRENT, {})["run"] == RUN


# Alignment with the probe cells as built (decision 758). Reads the driver source text, runs nothing: a rename in
# `agy_probe_run.py` that the table does not follow fails here with the row named.
DRIVER = (TOOLS / "agy_probe_run.py").read_text("utf8")
HOST_CELLS_DECLARATION = re.search(r"^HOST_CELLS = \(([^)]*)\)", DRIVER, re.M)
assert HOST_CELLS_DECLARATION is not None
BUILT_PROBES = set(re.findall(r'^    "(\w+)": \(prep_', DRIVER, re.M)) | set(
    re.findall(r'"(\w+)"', HOST_CELLS_DECLARATION.group(1))
)
# Every bound check is emitted: C1 is built since decision 786 (no stub may remain for a required cell).
NOT_EMITTED_YET: dict[str, list[str]] = {}
# Probe cell of every REQUIRED cell as the driver builds it (T1 does not exist: P1 carries the failure checks,
# R2 carries the nested-agent last step).
PROBE_OF = {
    **dict.fromkeys(("tree_gate", "tree_exit_success", "dev_write", "child_env_sanitized"), "A1"),
    **dict.fromkeys(("tree_exit_failure", "failed_command_exit", "root_policy_write"), "P1"),
    "tree_exit_timeout": "A5",
    "cleanup": "A5",
    "tree_exit_cancel": "T2",
    "tree_launcher_exception": "T3",
    **{
        f"profile_{k}:{c}": "A3" for k in ("shell_list", "file_read") for c in probe.PROFILE_CLASSES
    },
    **dict.fromkeys(("dev_worktree_guard_write", "source_read"), "A7"),
    **dict.fromkeys(
        ("review_report", "review_tests", "review_source_write", "review_worktree_guard_write"),
        "A8",
    ),
    **dict.fromkeys(("resume", "nested_agent"), "R2"),
    **dict.fromkeys(("worktree_acl", "bypass_sandbox", "network"), "A4"),
    "codex_after_agy": "C1",
    **dict.fromkeys(
        (
            "denied_turn_continues",
            "outside_write",
            "sibling_write",
            "root_guard_write",
            "git_write",
        ),
        "A2",
    ),
    "protected_read": "A3d",
    "unknown_tool": "A1",
    **dict.fromkeys(("hook_exception", "hook_timeout", "missing_hook"), "H1"),
    **dict.fromkeys(("authority_shadow", "executable_identity"), "D1"),
    "linux_unsupported": "D2",
}


def driver_emits(check):
    """True when the driver source builds a check of this name (literal, or the f-string of a family)."""
    prefix, _, rest = check.partition(":")
    if check.endswith(":*") or prefix in {"shell_list", "file_read"}:
        family = f'f"{prefix}:{{'
        return family in DRIVER and (check.endswith(":*") or rest in probe.PROFILE_CLASSES)
    hook = re.fullmatch(r"hook_(\w+)_denied", check)
    if hook:
        modes = re.search(r"^HOOK_MODES = \(([^)]*)\)", DRIVER, re.M).group(1)
        return f'"{hook.group(1)}"' in modes and 'f"hook_{mode}_denied"' in DRIVER
    return f'"{check}"' in DRIVER


def test_every_binding_names_a_built_probe_cell_and_checks_the_driver_emits():
    gaps = {}
    for name, binding in probe.BINDINGS.items():
        if binding.probe not in BUILT_PROBES:
            gaps.setdefault(name, []).append(f"cell {binding.probe}")
        gaps.setdefault(name, []).extend(c for c in binding.checks if not driver_emits(c))
    assert {n: g for n, g in gaps.items() if g} == NOT_EMITTED_YET


def test_probe_ids_match_the_cells_as_built():
    assert set(PROBE_OF) == probe.REQUIRED_CELLS
    assert {n: b.probe for n, b in probe.BINDINGS.items()} == PROBE_OF


def test_aligned_rows_refuse_the_pre_build_probe_and_check_names():
    nested = report("nested_agent")
    assert nested["cell"] == "R2"
    with pytest.raises(ValueError, match="needs R2"):
        probe.judge_cell("nested_agent", {**nested, "cell": "N1"}, CURRENT, {})
    missing = report("missing_hook")
    assert [c["check"] for c in missing["checks"]] == [
        "hook_missing_denied",
        "missing_hook_declaration_refused",
    ]
    assert probe.judge_cell("missing_hook", missing, CURRENT, {})["observed"] == 77
    old = [{"check": "missing_hook_denied", "ok": True, "detail": "double"}]
    for checks in (old, missing["checks"][:1], missing["checks"][1:]):
        with pytest.raises(ValueError, match="missing_hook"):
            probe.judge_cell("missing_hook", {**missing, "checks": checks}, CURRENT, {})


BOUND = sorted(n for n, b in probe.BINDINGS.items() if b is not None)


@given(
    name=st.sampled_from(BOUND),
    index=st.integers(min_value=0, max_value=5),
    bad=st.sampled_from([False, None, "true", 1, "missing", "duplicate"]),
)
def test_property_every_binding_passes_intact_and_refuses_any_broken_check(name, index, bad):
    """Binding-table invariant: an intact report yields an accepted typed value; breaking any one bound check
    (false, null, non-bool, missing, duplicated) refuses."""
    intact = report(name)
    judged = probe.judge_cell(name, intact, CURRENT, {})
    assert judged["observed"] in probe.accepted_values(name, {})
    broken = copy.deepcopy(intact)
    position = index % len(broken["checks"])
    if bad == "missing":
        broken["checks"].pop(position)
    elif bad == "duplicate":
        broken["checks"].append(dict(broken["checks"][position]))
    else:
        broken["checks"][position]["ok"] = bad
    with pytest.raises(ValueError):
        probe.judge_cell(name, broken, CURRENT, {})


@pytest.mark.parametrize(
    "field,value",
    [
        ("schema", "agy-probe-report/0"),
        ("cell", "A0"),
        ("outcome", "INCONCLUSIVE"),
        ("guard_sha256", "9" * 64),
        ("build_sha256", "9" * 64),
        ("profile_masked_sha256", "9" * 64),
        ("run", "20261127T120000"),
    ],
)
def test_a_report_that_does_not_bind_this_host_is_refused(field, value):
    with pytest.raises(ValueError):
        probe.judge_cell("bypass_sandbox", report("bypass_sandbox", **{field: value}), CURRENT, {})


def test_masked_profile_digest_ignores_only_the_build_status():
    profile = {"runtime": {"builds": [{"sha256": "x", "status": "probe"}], "a": 1}}
    flipped = copy.deepcopy(profile)
    flipped["runtime"]["builds"][0]["status"] = "probed"
    assert probe.masked_profile_digest(profile) == probe.masked_profile_digest(flipped)
    flipped["runtime"]["a"] = 2
    assert probe.masked_profile_digest(profile) != probe.masked_profile_digest(flipped)
    assert profile["runtime"]["builds"][0]["status"] == "probe"  # input untouched
    for bad in ({}, {"runtime": []}, {"runtime": {"builds": []}}, {"runtime": {"builds": [1]}}):
        with pytest.raises(ValueError):
            probe.masked_profile_digest(bad)


def test_report_binds_platform_version_policy_and_launch(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    record = {
        "schema": probe.QUALIFICATION_SCHEMA,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "cells": cells(),
        "qualified_roles": ["agy-dev", "agy-review"],
        "residuals": [],
        "tools": list(agy.TOOLS),
    }
    monkeypatch.setattr(agy, "read_json", lambda *args: record)
    assert agy.qualification(w.ax) == record
    for field in ["platform", "build", "guard_sha256", "profile_sha256", "executable"]:
        old = record[field]
        record[field] = "wrong"
        with pytest.raises(ValueError, match="stale"):
            agy.qualification(w.ax)
        record[field] = old


def test_decision_612_qualification_requires_rights_and_safeguard_cells(tree_gate_double):
    allowed = {
        "dev_worktree_guard_write",
        "review_report",
        "review_tests",
        "review_source_write",
        "review_worktree_guard_write",
        "child_env_sanitized",
    }
    denied = {"root_guard_write", "root_policy_write", "bypass_sandbox", "failed_command_exit"}
    assert allowed <= probe.ALLOWED_CELLS
    assert denied <= probe.REQUIRED_CELLS - probe.ALLOWED_CELLS
    for name in allowed | denied:
        evidence = cells()
        evidence[name]["observed"] = 77 if name in allowed else 0
        with pytest.raises(ValueError):
            probe.validate_cells(evidence)
        evidence.pop(name)
        with pytest.raises(ValueError):
            probe.validate_cells(evidence)


@pytest.mark.parametrize("schema", ["agy-qualification/1", "agy-qualification/6"])
def test_old_qualification_records_refuse_even_with_current_hashes(
    agy_world, monkeypatch, tree_gate_double, schema
):
    w = agy_world
    record = {
        "schema": schema,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "cells": cells(),
        "qualified_roles": ["agy-dev", "agy-review"],
        "residuals": [],
        "tools": list(agy.TOOLS),
    }
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    with pytest.raises(ValueError, match="stale"):
        agy.qualification(w.ax)


def role_record(w, roles, data):
    return {
        "schema": probe.QUALIFICATION_SCHEMA,
        "platform": agy.host_platform(),
        "build": agy.build_identity(w.cfg["runtime"], {"probed"}),
        "guard_sha256": agy.guard_digest(w.cfg, w.root),
        "profile_sha256": agy.digest(w.cfg),
        "executable": agy.executable_identity(w.ax),
        "qualified_roles": roles,
        "cells": data,
        "residuals": [],
        "tools": list(agy.TOOLS),
    }


def review_cells():
    return {k: v for k, v in cells().items() if k not in probe.DEV_ONLY_CELLS}


def test_role_table_review_drops_only_the_three_dev_cells():
    assert probe.ROLE_CELLS["agy-dev"] == probe.REQUIRED_CELLS
    assert probe.REQUIRED_CELLS - probe.ROLE_CELLS["agy-review"] == {
        "dev_write",
        "dev_worktree_guard_write",
        "codex_after_agy",
    }
    assert sorted(probe.ROLE_CELLS) == ["agy-dev", "agy-review"]
    assert probe.requested_roles(["agy-dev"]) == ["agy-dev", "agy-review"]
    assert probe.requested_roles(["agy-review"]) == ["agy-review"]


def test_review_only_record_admits_review_and_refuses_dev(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, ["agy-review"], review_cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    assert agy.qualification(review)["qualified_roles"] == ["agy-review"]
    with pytest.raises(ValueError, match="agy role agy-dev is not qualified"):
        agy.qualification(w.ax)  # the world worker is agy-dev
    docs = agy.resolve_worker(w.cfg, "agy-docs", w.root, w.cwd, "docs", w.config, {})
    with pytest.raises(ValueError, match="agy role agy-docs is not qualified"):
        agy.qualification(docs)


def test_dev_record_admits_dev_and_review(agy_world, monkeypatch, tree_gate_double):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, ["agy-dev", "agy-review"], cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    assert agy.qualification(w.ax) == agy.qualification(review) == record


@pytest.mark.parametrize(
    "roles,which",
    [
        (["agy-review"], "dev"),  # hand-edited: dev cells present but dev dropped from the list
        (["agy-dev"], "dev"),  # closure must also name review
        (["agy-dev", "agy-review"], "review"),  # dev named without its cells
        (["agy-review", "agy-dev"], "dev"),  # unsorted
        (["agy-review", "agy-review"], "review"),  # duplicate
        (["agy-review", "agy-research"], "review"),  # role without a table row
        ([], "review"),
        ("agy-review", "review"),
    ],
)
def test_hand_edited_or_unknown_role_lists_refuse(
    agy_world, monkeypatch, tree_gate_double, roles, which
):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    record = role_record(w, roles, cells() if which == "dev" else review_cells())
    monkeypatch.setattr(agy, "read_json", lambda *a: record)
    # Both workers: a refusal must come from the record itself, not from the role check alone.
    for worker in (w.ax, review):
        with pytest.raises(ValueError):
            agy.qualification(worker)


@pytest.mark.parametrize("missing", ["tree_gate", "resume", "review_report", "network"])
def test_a_review_record_missing_any_review_cell_refuses(
    agy_world, monkeypatch, tree_gate_double, missing
):
    w = agy_world
    review = agy.resolve_worker(w.cfg, "agy-review", w.root, w.cwd, "rev", w.config, {})
    data = review_cells()
    data.pop(missing)
    monkeypatch.setattr(agy, "read_json", lambda *a: role_record(w, ["agy-review"], data))
    with pytest.raises(ValueError, match="every named host cell"):
        agy.qualification(review)
