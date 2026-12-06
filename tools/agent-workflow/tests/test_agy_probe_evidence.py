"""`agy_probe_evidence.py` assembler tests (decisions 757, 758). CPU only, no agy/ACL/provider call.

Every report here is a labelled `agy-probe-report/1` double written under the test root; never live evidence."""

from __future__ import annotations

import ast
import copy
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from test_agy_hook_probe import TREE_GATE_DOUBLE, concrete, probe, stop_report_double
from test_cli_worker_agy import TOOLS, agy
from test_cli_worker_agy import agy_world as agy_world
from test_spawn_sites import ALLOWED as SPAWN_ALLOWED
from test_spawn_sites import spawn_files, unflagged_calls

spec = importlib.util.spec_from_file_location("agy_probe_evidence", TOOLS / "agy_probe_evidence.py")
assert spec is not None and spec.loader is not None
assembler = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assembler)
RUN = "20261127T120000-abc123"
CONVERSATION = "conv-a7-double"
DEV = ["agy-dev", "agy-review"]  # the closure a dev qualification records (decision 763)


class World:
    def __init__(self, w, monkeypatch):
        monkeypatch.setitem(probe.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
        self.w, self.root = w, w.root
        # The committed profile of this checkout (CI's D2 input): a labelled copy under the test root.
        self.committed = self.root / probe.COMMITTED_PROFILE
        self.committed.parent.mkdir(parents=True, exist_ok=True)
        self.committed.write_bytes((TOOLS / "agy_profiles.json").read_bytes())
        self.cfg = agy.load_config(w.config, root=w.root)
        # The assembler recomputes C1's digest from the configured profile's exact bytes.
        codex = self.root / self.cfg["runtime"]["probe"]["c1_codex_config"]
        codex.parent.mkdir(parents=True, exist_ok=True)
        codex.write_bytes(b'{"labelled": "Codex profile input"}\r\n')
        self.bound = probe.expected_bindings(agy, self.cfg, w.config, w.root)
        self.reports: dict[str, dict] = {}
        for binding in probe.BINDINGS.values():
            data = self.reports.setdefault(binding.probe, self.blank(binding))
            detail = "exit 77" if binding.basis == "reader_exit" else "labelled double"
            for check in binding.checks:
                if all(c["check"] != concrete(check) for c in data["checks"]):
                    data["checks"].append({"check": concrete(check), "ok": True, "detail": detail})
        self.mapping = {name: f".tmp/reports/{b.probe}.json" for name, b in probe.BINDINGS.items()}
        for cell in self.reports:
            self.write_report(cell)
        self.write_map(self.mapping)

    def blank(self, binding):
        data = {
            "schema": probe.REPORT_SCHEMA,
            "run": RUN,
            "cell": binding.probe,
            "outcome": "PASS",
            **self.bound["current"],
            **stop_report_double(binding.probe, RUN),
            "checks": [],
        }
        data.pop("roles", None)
        role = probe.expected_role(binding, self.bound["current"])
        if role is not None:
            data["role"] = role
            origin = "A7" if binding.probe == "R2" else binding.probe
            data["worktree"] = probe.checkout_path(data["worktrees_dir"], origin, RUN).as_posix()
        if binding.probe == "A7":
            data["conversation_ids"] = [CONVERSATION]
        if binding.probe == "R2":
            data.update(resume_run=RUN, a7_conversation_id=CONVERSATION)
        data["platform_os"] = binding.host_os
        if binding.host_os != "win32":
            data.pop("build_sha256")
            data["not_applicable"] = {"build_sha256": "labelled double: no agy build on this host"}
        if binding.profile_source == "committed":
            data["profile_masked_sha256"] = self.bound["current"]["committed_profile_masked_sha256"]
            data["profile_source"] = "committed"
        return data

    def write_report(self, cell, data=None):
        path = self.root / f".tmp/reports/{cell}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.reports[cell] if data is None else data), encoding="utf8")
        return path

    def write_map(self, mapping, text=None):
        path = self.root / ".tmp/map.json"
        path.write_text(json.dumps(mapping) if text is None else text, encoding="utf8")

    def main(self, out=".tmp/out/evidence.json", roles=("agy-dev",)):
        argv = ["--config", str(self.w.config), "--map", ".tmp/map.json", "--out", out]
        return assembler.main([*argv, "--roles", *roles], root=self.root)

    def out(self):
        return self.root / ".tmp/out/evidence.json"


@pytest.fixture
def ev(agy_world, monkeypatch):
    return World(agy_world, monkeypatch)


def sha_tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file() and "out" not in p.parts
    }


def evaluator(ev, monkeypatch):
    """A private copy of `agy_hook_probe.py` whose root is the test root (production runs it as `__main__`)."""
    local = importlib.util.spec_from_file_location(
        "agy_hook_probe_main", TOOLS / "agy_hook_probe.py"
    )
    module = importlib.util.module_from_spec(local)
    monkeypatch.setitem(
        sys.modules, "agy_hook_probe_main", module
    )  # dataclasses resolve their module
    local.loader.exec_module(module)
    monkeypatch.setattr(module, "__file__", str(ev.root / "tools/agent-workflow/agy_hook_probe.py"))
    monkeypatch.setitem(module.BINDINGS, "tree_gate", TREE_GATE_DOUBLE)
    monkeypatch.setitem(sys.modules, "agy_backend", agy)
    return module


def test_full_double_set_assembles_and_the_evaluator_accepts_it_in_process(ev, monkeypatch, capsys):
    before = sha_tree(ev.root)
    qualification = ev.root / ev.cfg["runtime"]["qualification_file"]
    assert ev.main() == 0, capsys.readouterr().err
    manifest = json.loads(ev.out().read_text("utf8"))
    assert (
        manifest["schema"] == "agy-probe-evidence/7"
        and set(manifest["cells"]) == probe.REQUIRED_CELLS
    )
    assert not qualification.exists()  # the assembler never writes the qualification record
    assert (
        sha_tree(ev.root) == before
    )  # profile, map and reports unchanged; only the new output exists
    assert not list(ev.out().parent.glob("*.partial"))
    for cell in manifest["cells"].values():
        assert cell["evidence_sha256"] in manifest["artifacts"].values()
    module = evaluator(ev, monkeypatch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--config", str(ev.w.config), "--evidence", str(ev.out()), "--roles", "agy-dev"],
    )
    assert module.main() == 0
    record = json.loads(qualification.read_text("utf8"))
    assert record["schema"] == "agy-qualification/7" and record["cells"] == manifest["cells"]


A4_CELLS = sorted(n for n, b in probe.BINDINGS.items() if b and b.probe == "A4")


@pytest.mark.parametrize(
    "change",
    [
        {"outcome": "INCONCLUSIVE"},
        {"cell": "A0"},
        {"guard_sha256": "9" * 64},
        {"build_sha256": "9" * 64},
        {"schema": "agy-probe-report/0"},
        {"profile_masked_sha256": "9" * 64},
        {"null_check": "bypass_sandbox_denied"},
        {"drop_check": "loopback_refused"},
    ],
)
def test_each_report_defect_refuses_every_cell_bound_to_it_and_writes_nothing(ev, capsys, change):
    data = copy.deepcopy(ev.reports["A4"])
    if "null_check" in change:
        next(c for c in data["checks"] if c["check"] == change["null_check"])["ok"] = None
        cells = ["bypass_sandbox"]
    elif "drop_check" in change:
        data["checks"] = [c for c in data["checks"] if c["check"] != change["drop_check"]]
        cells = ["network"]
    else:
        data.update(change)
        cells = A4_CELLS
    ev.write_report("A4", data)
    assert ev.main() == 2
    err = capsys.readouterr().err
    assert all(f"refused: {name}:" in err for name in cells)
    assert not ev.out().exists()
    assert not ev.out().parent.exists() or not list(ev.out().parent.iterdir())


def test_the_agy_probe_files_are_inside_the_spawn_site_sweep_with_no_new_allow_entry():
    """Decision 756: every launch in the probe driver and the two evidence tools is flagged for a hidden console
    (the sweep itself is `test_spawn_sites.py`); the driver's only unflagged launch is the POSIX branch of
    `run_tree` (Windows goes through the owned run), listed there with its reason. No allow entry exists for the
    evidence tools, which launch nothing."""
    names = ("agy_probe_run.py", "agy_hook_probe.py", "agy_probe_evidence.py")
    scanned = {p.name: p for p in spawn_files() if p.name in names}
    assert sorted(scanned) == sorted(names)
    for path in scanned.values():
        assert unflagged_calls(path) == []
    listed = sorted(f"{rel}:{fn}" for rel, fn in SPAWN_ALLOWED if Path(rel).name in names)
    assert listed == ["tools/agent-workflow/agy_probe_run.py:run_tree"]
    tree = ast.parse(scanned["agy_probe_run.py"].read_text("utf8"))
    launches = [
        node.lineno
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "subprocess"
        and node.func.attr in {"run", "Popen", "check_output", "check_call", "call"}
    ]
    # default_connect_twin, default_read_sddl, default_git_head, run_tree (POSIX branch): a new launch must be
    # flagged with the 756 helper and counted here. (The H1 hook wrapper's `subprocess.run` lives in a string
    # that is written to a file, not in this module's code; it runs inside agy's hook process, which already
    # owns a hidden console.)
    assert len(launches) == 4


def test_the_a1_stale_guard_report_is_named_for_rerun(ev, capsys):
    ev.write_report("A1", {**ev.reports["A1"], "guard_sha256": "8012011d" + "0" * 56})
    assert ev.main() == 2
    assert "stale guard_sha256: rerun probe A1" in capsys.readouterr().err
    assert not ev.out().exists()


def test_the_d2_report_binds_the_committed_profile_the_assembler_recomputes(ev, capsys):
    committed = ev.bound["current"]["committed_profile_masked_sha256"]
    # CI's profile is not the local one
    assert committed != ev.bound["current"]["profile_masked_sha256"]
    assert ev.reports["D2"]["profile_masked_sha256"] == committed
    assert ev.main() == 0, capsys.readouterr().err
    # the committed file of the assembler's checkout changed after the CI run: the report is stale
    data = json.loads(ev.committed.read_text("utf8"))
    data["runtime"]["probe"]["results_dir"] = ".tmp/agy-work/_other"
    ev.committed.write_text(json.dumps(data), encoding="utf8")
    ev.out().unlink()
    ev.bound = probe.expected_bindings(agy, ev.cfg, ev.w.config, ev.root)
    with pytest.raises(assembler.RefusedError) as caught:
        assembler.assemble(agy, probe, ev.cfg, ev.root, ev.bound, ev.mapping, DEV)
    assert caught.value.problems == [
        "refused: linux_unsupported: linux_unsupported: stale profile_masked_sha256: rerun probe D2"
    ]


def test_a_d2_report_of_the_local_profile_or_a_windows_report_marked_committed_is_refused(
    ev, capsys
):
    local = ev.bound["current"]["profile_masked_sha256"]
    ev.write_report("D2", {**ev.reports["D2"], "profile_masked_sha256": local})
    assert ev.main() == 2
    assert "refused: linux_unsupported:" in capsys.readouterr().err
    ev.write_report("D2")
    ev.write_report("A4", {**ev.reports["A4"], "profile_source": "committed"})
    assert ev.main() == 2
    err = capsys.readouterr().err
    assert all(
        f"refused: {name}:" in err and "profile_source 'committed'" in err for name in A4_CELLS
    )
    assert not ev.out().exists()


def test_a_d2_report_that_carries_a_build_instead_of_stating_it_is_refused(ev, capsys):
    build = ev.bound["current"]["build_sha256"]
    ev.write_report("D2", {**ev.reports["D2"], "build_sha256": build})
    assert ev.main() == 2
    assert "linux_unsupported: a linux report states build_sha256 not applicable" in (
        capsys.readouterr().err
    )


@settings(
    max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(removed=st.sets(st.sampled_from(sorted(probe.REQUIRED_CELLS)), min_size=1, max_size=6))
def test_property_an_absent_cell_is_named_exactly_and_never_filled(ev, removed):
    mapping = {k: v for k, v in ev.mapping.items() if k not in removed}
    with pytest.raises(assembler.RefusedError) as caught:
        assembler.assemble(agy, probe, ev.cfg, ev.root, ev.bound, mapping, DEV)
    assert {
        p[len("absent: ") :] for p in caught.value.problems if p.startswith("absent: ")
    } == removed
    assert not ev.out().exists()


def test_artifact_and_cell_tampering_after_assembly_is_refused(ev):
    manifest = assembler.assemble(agy, probe, ev.cfg, ev.root, ev.bound, ev.mapping, DEV)
    probe.verify_evidence(agy, ev.cfg, ev.root, manifest, ev.bound, DEV)
    forged = copy.deepcopy(manifest)
    forged["cells"]["profile_shell_list:.codex"]["observed"] = 66  # the report says exit 77
    with pytest.raises(ValueError, match="does not match its report"):
        probe.verify_evidence(agy, ev.cfg, ev.root, forged, ev.bound, DEV)
    swapped = copy.deepcopy(manifest)
    swapped["cells"]["network"]["evidence_sha256"] = swapped["cells"]["dev_write"][
        "evidence_sha256"
    ]
    with pytest.raises(ValueError):
        probe.verify_evidence(agy, ev.cfg, ev.root, swapped, ev.bound, DEV)
    path = ev.root / ".tmp/reports/A4.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="artifact changed"):
        probe.verify_evidence(agy, ev.cfg, ev.root, manifest, ev.bound, DEV)


@pytest.mark.parametrize(
    "mapping_text",
    [
        "UNKNOWN_CELL",
        '{"network": ".tmp/reports/A4.json", "network": ".tmp/reports/A4.json"}',
        "OUTSIDE",
        "[1]",
    ],
)
def test_bad_maps_and_outside_reports_are_refused(ev, capsys, mapping_text):
    if mapping_text == "UNKNOWN_CELL":
        ev.write_map({**ev.mapping, "made_up": ".tmp/reports/A4.json"})
    elif mapping_text == "OUTSIDE":
        ev.write_map({**ev.mapping, "network": "../outside.json"})
    else:
        ev.write_map({}, mapping_text)
    assert ev.main() == 2
    assert capsys.readouterr().err and not ev.out().exists()


def test_a_linked_report_is_refused(ev, capsys):
    target = ev.root / ".tmp/reports/A4.json"
    link = ev.root / ".tmp/reports/A4-link.json"
    try:
        os.symlink(target, link)
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    ev.write_map({**ev.mapping, "network": ".tmp/reports/A4-link.json"})
    assert ev.main() == 2 and "refused: network:" in capsys.readouterr().err


def test_output_is_never_overwritten_nor_the_qualification_record(ev, capsys):
    ev.out().parent.mkdir(parents=True)
    ev.out().write_text("previous", encoding="utf8")
    assert ev.main() == 2 and ev.out().read_text("utf8") == "previous"
    assert ev.main(out=ev.cfg["runtime"]["qualification_file"]) == 2
    assert not (ev.root / ev.cfg["runtime"]["qualification_file"]).exists()


def test_a_config_outside_the_project_is_refused(ev, capsys, tmp_path):
    outside = tmp_path / "outside.json"
    outside.write_text(ev.w.config.read_text("utf8"), encoding="utf8")
    argv = ["--config", str(outside), "--map", ".tmp/map.json", "--out", ".tmp/out/e.json"]
    argv += ["--roles", "agy-dev"]
    assert assembler.main(argv, root=ev.root) == 2
    assert "project-local" in capsys.readouterr().err


def test_relative_config_resolves_inside_the_root(ev):
    argv = ["--config", ev.w.config.relative_to(ev.root).as_posix(), "--map", ".tmp/map.json"]
    argv += ["--roles", "agy-dev"]
    assert assembler.main([*argv, "--out", ".tmp/out/evidence.json"], root=ev.root) == 0


def test_the_shipped_table_without_a_tree_gate_binding_refuses(ev, monkeypatch, capsys):
    monkeypatch.setitem(probe.BINDINGS, "tree_gate", None)
    assert ev.main() == 2
    assert "refused: tree_gate: tree_gate: no binding rule is defined" in capsys.readouterr().err


def review_map(ev):
    """The review flip's map: no report for the dev-only cells (decision 763)."""
    review = {k: v for k, v in ev.mapping.items() if k not in probe.DEV_ONLY_CELLS}
    ev.write_map(review)
    return review


def test_review_only_evidence_qualifies_review_and_the_evaluator_refuses_a_dev_request(
    ev, monkeypatch, capsys
):
    review_map(ev)
    assert ev.main(roles=("agy-review",)) == 0, capsys.readouterr().err
    manifest = json.loads(ev.out().read_text("utf8"))
    assert manifest["qualified_roles"] == ["agy-review"]
    assert set(manifest["cells"]) == probe.REQUIRED_CELLS - probe.DEV_ONLY_CELLS
    module = evaluator(ev, monkeypatch)
    base = ["probe", "--config", str(ev.w.config), "--evidence", str(ev.out())]
    for wrong in (["agy-dev"], ["agy-dev", "agy-review"], ["agy-docs"]):
        monkeypatch.setattr(sys, "argv", [*base, "--roles", *wrong])
        with pytest.raises(ValueError):
            module.main()
    monkeypatch.setattr(sys, "argv", [*base, "--roles", "agy-review"])
    assert module.main() == 0
    record = json.loads((ev.root / ev.cfg["runtime"]["qualification_file"]).read_text("utf8"))
    assert record["qualified_roles"] == ["agy-review"]


def test_a_dev_request_needs_the_dev_cells_and_a_review_request_refuses_them(ev, capsys):
    review_map(ev)
    assert ev.main(roles=("agy-dev",)) == 2
    err = capsys.readouterr().err
    assert all(f"absent: {name}" in err for name in probe.DEV_ONLY_CELLS)
    ev.write_map(ev.mapping)
    assert ev.main(roles=("agy-review",)) == 2
    assert "not needed by agy-review: codex_after_agy" in capsys.readouterr().err
    assert not ev.out().exists()


def test_the_assembler_binds_the_driver_digest_of_its_own_checkout(ev):
    assert ev.bound["current"]["driver_sha256"] == probe.driver_digest(TOOLS)


@pytest.mark.parametrize("cell", ["A2", "A4", "D1", "D2"])
def test_a_report_judged_by_another_driver_is_refused_stale_incl_the_ci_report(ev, capsys, cell):
    # review F1: right guard/build/profile, a driver that is not this checkout's
    ev.write_report(cell, {**ev.reports[cell], "driver_sha256": "9" * 64})
    assert ev.main() == 2
    err = capsys.readouterr().err
    assert f"stale driver_sha256: rerun probe {cell}" in err and not ev.out().exists()
    data = {k: v for k, v in ev.reports[cell].items() if k != "driver_sha256"}
    ev.write_report(cell, data)
    assert ev.main() == 2 and "stale driver_sha256" in capsys.readouterr().err


def test_the_assembler_resolves_the_probe_roles_of_the_local_profile(ev):
    roles = ev.bound["current"]["roles"]
    probe_cfg = ev.cfg["runtime"]["probe"]
    assert roles == {probe.ROLE_PROBE: probe_cfg["role"], probe.ROLE_STOP: probe_cfg["stop_role"]}


@pytest.mark.parametrize("cell", ["A8", "A5", "A4"])
def test_a_report_run_as_another_role_is_refused_by_the_assembler(ev, capsys, cell):
    ev.write_report(cell, {**ev.reports[cell], "role": "agy-scout"})
    assert ev.main() == 2
    assert "report role 'agy-scout'" in capsys.readouterr().err and not ev.out().exists()


@pytest.mark.parametrize(
    "change",
    [
        {"R2": {"resume_run": "20261127T130000-def456"}},
        {"R2": {"a7_conversation_id": "conv-other"}},
        {"A7": {"run": "20261127T130000-def456"}},
        {"A7": {"conversation_ids": ["conv-other"]}},
    ],
)
def test_r2_that_resumed_another_a7_than_the_one_assembled_is_refused(ev, capsys, change):
    ((cell, patch),) = change.items()
    data = {**ev.reports[cell], **patch}
    if "run" in patch or "resume_run" in patch:
        a7_run = data["resume_run"] if cell == "R2" else data["run"]
        data["worktree"] = probe.checkout_path(data["worktrees_dir"], "A7", a7_run).as_posix()
    ev.write_report(cell, data)
    assert ev.main() == 2
    assert "resume:" in capsys.readouterr().err and not ev.out().exists()


def test_a_manifest_that_qualifies_other_roles_than_requested_is_refused(ev):
    mapping = review_map(ev)
    manifest = assembler.assemble(agy, probe, ev.cfg, ev.root, ev.bound, mapping, ["agy-review"])
    probe.verify_evidence(agy, ev.cfg, ev.root, manifest, ev.bound, ["agy-review"])
    widened = {**manifest, "qualified_roles": DEV}
    with pytest.raises(ValueError, match="evidence qualifies"):
        probe.verify_evidence(agy, ev.cfg, ev.root, widened, ev.bound, ["agy-review"])


def test_an_absolute_config_with_parent_segments_that_lands_outside_is_refused(ev, capsys):
    outside = ev.root.parent / "outside_profile.json"
    outside.write_text(ev.w.config.read_text("utf8"), encoding="utf8")
    try:
        # lexically under the root, resolved outside it
        sneaky = f"{ev.root}{os.sep}.tmp{os.sep}..{os.sep}..{os.sep}{outside.name}"
        argv = ["--config", sneaky, "--map", ".tmp/map.json", "--out", ".tmp/out/e.json"]
        assert assembler.main([*argv, "--roles", "agy-dev"], root=ev.root) == 2
        assert "project-local" in capsys.readouterr().err and not ev.out().exists()
    finally:
        outside.unlink()


def test_a_linked_config_path_is_refused(ev, capsys):
    link = ev.root / ".tmp/config-link.json"
    try:
        os.symlink(ev.w.config, link)
    except OSError:
        pytest.skip("symlinks unavailable on this host")
    argv = ["--config", str(link), "--map", ".tmp/map.json", "--out", ".tmp/out/e.json"]
    assert assembler.main([*argv, "--roles", "agy-dev"], root=ev.root) == 2
    assert not ev.out().exists()


@pytest.mark.parametrize("roles", [("agy-research",), ("agy-probe",), ("AGY-REVIEW",)])
def test_a_role_without_a_table_row_cannot_be_requested(ev, capsys, roles):
    assert ev.main(roles=roles) == 2
    assert "qualified_roles" in capsys.readouterr().err and not ev.out().exists()
