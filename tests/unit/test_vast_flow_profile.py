"""Flow profiles, listeners, experiment arms and transfer of the Vast rental (R3 batch F).

Evidence class: ``unit`` / ``contract``. Every render runs in a throw-away copy of ``configs/``
under ``tmp_path`` with fake same-rental reports (empty JSON files) and copies of the committed
plans standing in for the user's bound plans; no listener, model, GPU, network or credential is
used. The shell wrapper tests are skipped when no usable bash exists.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from image_correction import vast_flow_profile as vfp
from image_correction.vast_flow_profile import FlowProfileError
from tests.support.generation_polarity import (
    EDIT_LEDGER_AUTHORITY_CAUSE,
    with_generation_admission,
    with_renderer_reuse_stand_in,
)
from tests.support.tracked_configs import copy_tracked_tree
from tests.support.vlm_backend_profiles import bind_used_roles

EDIT_OVERLAY = "configs/overlays/vast-edit.yaml"
# PM ruling R1 known limit: a flow that merges the generation AND the edit overlay needs a listed
# authority for generation retrieval ``auto`` and none for the edit references, so no stand-in
# loads it; the all-flow renderer tests cover the other flows and these are asserted refused.
UNLOADABLE_FLOWS = ("generate-edit", "followups")
GENERATION_REFUSAL = "generation_pipeline.retrieval.mode auto can never admit a keyword"
EDIT_REFUSAL = "can never admit a keyword"
# The negation arm whose own overlay restores ``refuse`` + ``ledger``: its subject is negation.
REFUSED_ARMS = ("negation-word-list",)


def _causes(error: BaseException | None) -> list[str]:
    causes: list[str] = []
    while error is not None:
        causes.append(str(error))
        error = error.__cause__
    return causes


ROOT = Path(__file__).resolve().parents[2]
RAW_SPEC: dict[str, Any] = json.loads((ROOT / "configs/vast/flow-profiles.json").read_text("utf-8"))
RUN_DIR = "runs/vast/test"
BASE_CONFIG = "configs/evaluation/vast-l40s.local.yaml"
FLOWS = {
    "generation",
    "edit",
    "generate-edit",
    "followups",
    "edit-qwen",
    "edit-sdxl",
    "set-340-generation",
    "set-340-edit",
    "set-extra-generation",
    "set-extra-edit",
    "set-count-verify",
}
SET_FLOWS = (
    "set-340-generation",
    "set-340-edit",
    "set-extra-generation",
    "set-extra-edit",
    "set-count-verify",
)
# The registered 8 GB plans and the count set live in gitignored folders; the extra plans are
# committed (decision 496) and need no stand-in.
STAND_IN_FLOWS = tuple(flow_id for flow_id in SET_FLOWS if "extra" not in flow_id)
# Decision 505 (the 8 h one-L40S round) keeps these flows and arms in the committed spec, with
# their frozen plans, but the kit has no step for them; the set is exact so a new one is a
# deliberate edit. A group whose arms are all deferred has no compare step either.
DEFERRED_SET_FLOWS = (
    "set-340-generation",
    "set-340-edit",
    "set-extra-generation",
    "set-extra-edit",
)
DEFERRED_FLOWS = ("edit-qwen", "edit-sdxl", *DEFERRED_SET_FLOWS)
DEFERRED_ARMS = (
    "add-editor-placed",
    "negation-vlm",
    "negation-word-list",
    "placement-replan",
    "refverify-off",
    "relative-unverified",
)
DEFERRED_GROUPS = (
    "add-placement-mode",
    "negation-judgement",
    "placement-fallback",
    "ref-verify",
    "relative-count",
)
RUNNABLE_ARMS = sorted(
    arm_id for arm_id, body in RAW_SPEC["arms"].items() if body["reuse_flow_run"] is None
)
# Every flow except ``UNLOADABLE_FLOWS`` (defined below with its reason).
LOADABLE_FLOWS = sorted(FLOWS - {"generate-edit", "followups"})
REUSED_ARMS = sorted(
    arm_id for arm_id, body in RAW_SPEC["arms"].items() if body["reuse_flow_run"] is not None
)
STAND_INS = {
    "generation": "configs/evaluation/r3-vast-generation-plan.json",
    "edit": "configs/evaluation/r3-vast-edit-plan.json",
    "count": "configs/evaluation/count-verifier-set.example.json",
}
BOUND_PLANS = {
    "data/r3-e2e-edit/bound/r3-vast-edit-plan.json": "configs/evaluation/r3-vast-edit-plan.json",
    "data/r3-e2e-edit/bound/r3-vast-edit-qwen-plan.json": (
        "configs/evaluation/r3-vast-edit-qwen-plan.json"
    ),
    "data/r3-e2e-edit/bound/r3-vast-edit-sdxl-plan.json": (
        "configs/evaluation/r3-vast-edit-sdxl-plan.json"
    ),
}
HOST_JSON = ROOT / "configs/vast/l40s-host.json"
VLM_PROFILE = "configs/services/vlm-l40s.example.yaml"
VLM_COMMITTED_BUDGET = 45_000_000_000
# 46_073_741_824 (VLM phase) + 1 GiB (DINO idle context) + 2 GiB (restorer and reranker idle
# contexts) - 48_305_799_168 (the card in configs/hosts/l40s.example.yaml); a figure from the
# committed files, recomputed by the tripwire test from the refusal's own numbers.
VLM_ROSTER_SHORTFALL_BYTES = 989_168_128


def _spec(raw: dict[str, Any] | None = None) -> vfp.FlowProfileSpec:
    return vfp.parse_spec(copy.deepcopy(raw if raw is not None else RAW_SPEC))


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A project root with the committed configs, a rendered base profile and the bound plans."""

    from image_correction.vast_host import (
        load_host_profile,
        render_vast_embedding_profile,
        render_vast_profile,
    )

    root = tmp_path / "project"
    for name in ("configs", "prompts", "contracts"):
        # Tracked files only: rendered *.local.yaml files of an earlier run are not inputs.
        copy_tracked_tree(ROOT, root, name)
    host = load_host_profile(HOST_JSON)
    rendered = render_vast_profile((ROOT / "configs/dev.yaml").read_text("utf-8"), host)
    # Labelled test double (C11 e1; decisions 691, 693, 697): no committed profile lists a polarity
    # authority yet, so the committed flow documents are refused at load. This fixture tests the
    # renderer, so its scratch copy of the rendered base lists the test-only stand-in authority and
    # a judge second reader; the committed overlays and the real refusal are tested elsewhere.
    admitted = bind_used_roles(with_generation_admission(yaml.safe_load(rendered)))
    (root / BASE_CONFIG).write_text(
        yaml.safe_dump(admitted, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    # PM ruling R1: an edit flow has no admitting composition (706, e1, merged_vlm), so the
    # SCRATCH copy of the edit overlay (never the committed file) carries the labelled renderer
    # reuse stand-in; ``test_the_committed_edit_flows_are_refused_by_name`` pins the refusal of
    # every committed edit flow.
    edit_overlay = root / EDIT_OVERLAY
    reused = with_renderer_reuse_stand_in(yaml.safe_load(edit_overlay.read_text("utf-8")))
    edit_overlay.write_text(
        yaml.safe_dump(reused, sort_keys=False, allow_unicode=True), encoding="utf-8"
    )
    # Labelled test double (AUD-042 PERF-002): the committed rosters of the flows that run DINO
    # exceed the card by VLM_ROSTER_SHORTFALL_BYTES (``test_the_committed_dino_flow_rosters_...``
    # pins the refusal), so this SCRATCH copy of the VLM profile lowers its VRAM budget by exactly
    # that figure. The renderer tests below are about rendering, not about which budget to lower.
    vlm_profile = root / VLM_PROFILE
    lowered = vlm_profile.read_text("utf-8").replace(
        f"0: {VLM_COMMITTED_BUDGET}", f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES}"
    )
    assert lowered != vlm_profile.read_text("utf-8")
    vlm_profile.write_text(lowered, encoding="utf-8")
    (root / "configs/evaluation/vast-l40s-embedding.local.yaml").write_text(
        render_vast_embedding_profile(
            (ROOT / "configs/services/embedding.example.yaml").read_text("utf-8"), rendered, host
        ),
        encoding="utf-8",
    )
    for bound, source in BOUND_PLANS.items():
        (root / bound).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / source, root / bound)
    # Isolated arm and roster tests use the actual shared profile that launch would consume.
    vfp.render_services(
        vfp.RenderContext(root, _spec(), BASE_CONFIG, RUN_DIR, {}),
        ["dino-service"],
        knowledge_consumers={},
        knowledge_drafts={},
    )
    return root


def _reports(root: Path, spec: vfp.FlowProfileSpec, skip: str | None = None) -> dict[str, str]:
    """Create every producible same-rental report; returns report path -> content digest."""

    digests: dict[str, str] = {}
    for rows in spec.evidence.values():
        for row in rows:
            if row.report is None or row.report == skip:
                continue
            target = root / RUN_DIR / row.report
            target.parent.mkdir(parents=True, exist_ok=True)
            payload = json.dumps({"report": row.row_id}).encode()
            target.write_bytes(payload)
            digests[row.report] = hashlib.sha256(payload).hexdigest()
    return digests


def _spec_with_set_plans(root: Path) -> vfp.FlowProfileSpec:
    """The committed spec, with stand-in plans in place of the registered sets.

    The registered plans of the 439 run live in a gitignored runs/ folder, so the test pins the
    stand-in bytes instead: the pin check itself is exercised, not skipped.
    """

    raw = copy.deepcopy(RAW_SPEC)
    for flow_id in STAND_IN_FLOWS:
        kind = "count" if flow_id.endswith("verify") else flow_id.rsplit("-", 1)[1]
        body = raw["flows"][flow_id]
        target = root / body["plan"]
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / STAND_INS[kind], target)
        if body["plan_variant"] is not None:
            # Like the registered 8 GB plans: another cooldown and another output root.
            registered = json.loads(target.read_text("utf-8"))
            registered["inter_job_cooldown_seconds"] = 60
            registered["output_root"] = "runs/registered-8gb"
            target.write_text(json.dumps(registered, indent=2) + "\n", encoding="utf-8")
            body["plan_variant"]["cases_sha256"] = vfp.cases_digest(registered["cases"])
        if body["plan_sha256"] is not None:
            body["plan_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    return vfp.parse_spec(raw)


# ---------------------------------------------------------------------------------------
# The committed spec
# ---------------------------------------------------------------------------------------


def test_committed_spec_names_every_flow_arm_and_stage_state() -> None:
    spec = _spec()
    assert set(spec.flows) == FLOWS
    assert len(spec.arms) == 16
    states = {row.state for row in spec.stages}
    assert states == {"on", "off"}
    for row in spec.stages:
        if row.state == "on":
            assert row.checks, row.stage
        else:
            assert row.reason and not row.checks, row.stage


def test_committed_spec_latency_targets_follow_the_documented_limits() -> None:
    spec = _spec()
    assert {
        f: spec.flows[f].latency_target_seconds for f in ("generation", "edit", "generate-edit")
    } == {
        "generation": 30,
        "edit": 30,
        "generate-edit": 40,
    }


PACKAGE = "image_correction"
# run_flow.sh and the vast_host callers run these on the host's plain python3 (3.10 minimum)
# before the project venv exists; importing the package runs its __init__ first.
HOST_RUN_MODULES = ("__init__", "vast_host", "vast_flow_profile")
HOST_PYTHON = (3, 10)


def _module_level_imports(tree: ast.Module, module: str) -> list[tuple[str, bool]]:
    """Every import that runs when the module loads, as (dotted name, may be a submodule).

    Statements inside a def or class body are skipped (they run only when called), those inside
    if/try/with at module level are not. A relative import is resolved against the package.
    """

    found: list[tuple[str, bool]] = []
    pending: list[ast.stmt] = list(tree.body)
    while pending:
        node = pending.pop()
        if isinstance(node, ast.Import):
            found.extend((alias.name, False) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                # The package is flat: a leading dot (also in ``__init__``) names the package.
                base = ".".join([PACKAGE, *([base] if base else [])])
            found.append((base, False))
            found.extend((f"{base}.{alias.name}", True) for alias in node.names)
        elif not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for field_name in ("body", "orelse", "finalbody", "handlers"):
                pending.extend(getattr(node, field_name, []))
    return found


def _host_import_problems(source: Path, roots: tuple[str, ...] = HOST_RUN_MODULES) -> list[str]:
    """Imports reached from ``roots`` that are neither stdlib nor project files parseable on 3.10.

    ``source`` is the directory of the package. Relative and absolute project imports are both
    followed, so a 3.12-only leaf such as ``json_depth`` is found wherever it is imported from.
    """

    problems: list[str] = []
    seen: set[str] = set()
    pending = list(roots)
    stdlib = set(sys.stdlib_module_names) | {"__future__"}
    while pending:
        module = pending.pop()
        if module in seen:
            continue
        seen.add(module)
        path = source / f"{module}.py"
        try:
            text = path.read_text("utf-8")
            tree = ast.parse(text, filename=str(path), feature_version=HOST_PYTHON)
        except (OSError, SyntaxError) as error:
            problems.append(f"{module}: {type(error).__name__}: {error}")
            continue
        for name, maybe_module in _module_level_imports(tree, module):
            top, _, rest = name.partition(".")
            if top == PACKAGE:
                child = rest.split(".")[0] or "__init__"
                if maybe_module and not (source / f"{child}.py").exists():
                    continue
                pending.append(child)
            elif top not in stdlib and not maybe_module:
                problems.append(f"{module}: imports {name}, which is not in the standard library")
    return problems


def test_the_modules_the_host_python_imports_are_stdlib_only_and_parse_as_python_310() -> None:
    assert _host_import_problems(ROOT / "src" / PACKAGE) == []


def test_the_host_import_guard_follows_relative_imports_to_a_python_312_leaf(
    tmp_path: Path,
) -> None:
    # json_depth uses the PEP 695 ``type`` statement; the guard used to skip relative imports.
    package = tmp_path / PACKAGE
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "vast_host.py").write_text("import json\n", encoding="utf-8")
    (package / "leaf.py").write_text("type Alias = int | str\n", encoding="utf-8")
    (package / "vast_flow_profile.py").write_text("from .leaf import Alias\n", encoding="utf-8")
    problems = _host_import_problems(package)
    assert len(problems) == 1 and problems[0].startswith("leaf: SyntaxError"), problems
    (package / "vast_flow_profile.py").write_text("from . import leaf\n", encoding="utf-8")
    assert [p for p in _host_import_problems(package) if p.startswith("leaf:")]
    (package / "vast_flow_profile.py").write_text(
        f"from {PACKAGE}.leaf import Alias\n", encoding="utf-8"
    )
    assert [p for p in _host_import_problems(package) if p.startswith("leaf:")]
    (package / "vast_flow_profile.py").write_text("import yaml\n", encoding="utf-8")
    assert _host_import_problems(package) == [
        "vast_flow_profile: imports yaml, which is not in the standard library"
    ]
    (package / "vast_flow_profile.py").write_text(
        "def later() -> None:\n    import yaml\n    from .leaf import Alias\n", encoding="utf-8"
    )
    assert _host_import_problems(package) == []


@pytest.mark.parametrize("key", sorted(RAW_SPEC))
def test_a_missing_top_level_key_is_refused(key: str) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    del raw[key]
    with pytest.raises(FlowProfileError):
        _spec(raw)


def test_an_unknown_key_anywhere_is_refused() -> None:
    for path in (
        ("flows", "edit"),
        ("arms", "add-boxes"),
        ("services", "flux"),
        ("vlm_members", "l40s"),
    ):
        raw = copy.deepcopy(RAW_SPEC)
        node = raw
        for part in path:
            node = node[part]
        node["surprise"] = 1
        with pytest.raises(FlowProfileError):
            _spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["surprise"] = 1
    with pytest.raises(FlowProfileError):
        _spec(raw)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda raw: raw.update(schema="vast-flow-profiles/2"), "schema"),
        (lambda raw: raw["flows"]["edit"].update(config="nope"), "needs nope"),
        (lambda raw: raw["flows"]["edit"].update(services=["ghost"]), "ghost"),
        (lambda raw: raw["arms"]["add-boxes"].update(flow="ghost"), "ghost"),
        (lambda raw: raw["arms"]["add-boxes"].update(role="variant"), "baseline"),
        (lambda raw: raw["arms"]["add-boxes"].update(cases=11), "mixes"),
        (lambda raw: raw["stages"][0]["checks"][0].update(document="ghost"), "ghost"),
        (lambda raw: raw["services"]["flux"].update(port=0), "port"),
        (
            lambda raw: raw["documents"]["edit-config"].update(
                output="configs/evaluation/vast-flow-generation.local.yaml"
            ),
            "share",
        ),
        (
            lambda raw: raw["documents"]["edit-config"].update(output="configs/evaluation/x.yaml"),
            "local.yaml",
        ),
        (lambda raw: raw.update(arm_plan_directory="../escape"), "arm_plan_directory"),
        (lambda raw: raw["stages"][0].update(state="maybe"), "state"),
    ],
)
def test_a_wrong_value_or_reference_is_refused(mutate: Any, message: str) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    mutate(raw)
    with pytest.raises(FlowProfileError, match=message):
        _spec(raw)


def test_a_non_on_stage_without_a_reason_is_refused() -> None:
    raw = copy.deepcopy(RAW_SPEC)
    row = next(item for item in raw["stages"] if item["state"] != "on")
    row["reason"] = ""
    with pytest.raises(FlowProfileError):
        _spec(raw)


def test_a_duplicate_key_in_the_spec_file_is_refused(tmp_path: Path) -> None:
    root = tmp_path
    (root / "configs").mkdir()
    text = (ROOT / "configs/vast/flow-profiles.json").read_text("utf-8")
    (root / "configs/vast/").mkdir()
    (root / "configs/vast/flow-profiles.json").write_text(
        text.replace(
            '"schema": "vast-flow-profiles/1",',
            '"schema": "vast-flow-profiles/1", "schema": "x",',
            1,
        ),
        encoding="utf-8",
    )
    with pytest.raises(FlowProfileError, match="repeats"):
        vfp.load_spec(root)


# ---------------------------------------------------------------------------------------
# Paths, overlays, dotted values (property tests of the invariants)
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        "../x",
        "a/../b",
        "/abs",
        "C:/x",
        "a\\b",
        "a//b",
        "",
        ".",
        "./a",
        "a/./b",
        "a b",
        "a;b",
        "a/",
        "~/x",
    ],
)
def test_relative_path_refuses_escapes_and_odd_forms(value: str) -> None:
    with pytest.raises(FlowProfileError):
        vfp.relative_path(value, "value")


def test_relative_path_enforces_the_prefix_and_accepts_a_leading_dot_directory() -> None:
    assert vfp.relative_path(".tmp/a/b.json", "value", prefixes=(".tmp",)) == ".tmp/a/b.json"
    with pytest.raises(FlowProfileError):
        vfp.relative_path("runs/a", "value", prefixes=(".tmp",))


@given(st.text(max_size=40))
def test_relative_path_never_returns_an_escaping_or_unsafe_value(value: str) -> None:
    try:
        result = vfp.relative_path(value, "value")
    except FlowProfileError:
        return
    parts = result.split("/")
    assert result == value
    assert not result.startswith("/") and "\\" not in result and ".." not in parts
    assert "" not in parts and "." not in parts


_JSONISH = st.recursive(
    st.one_of(st.integers(), st.text(max_size=5), st.booleans(), st.none()),
    lambda children: st.one_of(
        st.lists(children, max_size=3),
        st.dictionaries(st.text(min_size=1, max_size=3), children, max_size=3),
    ),
    max_leaves=12,
)


@given(
    st.dictionaries(st.text(min_size=1, max_size=3), _JSONISH, max_size=4),
    st.dictionaries(st.text(min_size=1, max_size=3), _JSONISH, max_size=4),
)
def test_merge_overlay_merges_mappings_replaces_everything_else_and_never_aliases(
    base: dict[str, Any], overlay: dict[str, Any]
) -> None:
    merged = copy.deepcopy(base)
    snapshot = copy.deepcopy(overlay)
    vfp.merge_overlay(merged, overlay)
    assert overlay == snapshot
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            assert set(merged[key]) == set(base[key]) | set(value)
        else:
            assert merged[key] == value
            assert merged[key] is not value or not isinstance(value, dict | list)
    for key in base:
        assert key in merged


def test_set_path_replaces_an_existing_value_and_refuses_a_missing_one() -> None:
    document = {"a": {"b": 1, "c": [1]}}
    vfp.set_path(document, "a.b", "{0: 5}")
    assert document["a"]["b"] == {0: 5}
    with pytest.raises(FlowProfileError):
        vfp.set_path(document, "a.zzz", "1")
    with pytest.raises(FlowProfileError):
        vfp.set_path(document, "x.y", "1")
    with pytest.raises(FlowProfileError):
        vfp.set_path(document, "a.b", "[unclosed")


# ---------------------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("flow", ["generation", "edit"])
def test_the_committed_flow_documents_are_refused_until_an_authority_is_listed(
    project: Path, flow: str
) -> None:
    """Tripwire for the current state (C11 e1; decisions 691, 693, 697), not a goal.

    The committed overlays list no polarity authority, so over the unadmitted rendered base the
    real loader refuses them; the fixture's stand-in is the only reason the rest of this file
    renders. The test fails (and goes) the day a committed profile lists an approved authority.
    """

    from image_correction.vast_host import load_host_profile, render_vast_profile

    plain = render_vast_profile(
        (ROOT / "configs/dev.yaml").read_text("utf-8"), load_host_profile(HOST_JSON)
    )
    (project / BASE_CONFIG).write_text(plain, encoding="utf-8")
    # The committed edit overlay, not the fixture's renderer reuse stand-in.
    (project / EDIT_OVERLAY).write_bytes((ROOT / EDIT_OVERLAY).read_bytes())
    spec = _spec_with_set_plans(project)
    _reports(project, spec)

    with pytest.raises(FlowProfileError, match=f"document {flow}-config was refused") as caught:
        vfp.render_flow(
            vfp.RenderContext(
                root=project, spec=spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, built={}
            ),
            flow,
        )
    causes: list[str] = []
    error: BaseException | None = caught.value
    while error is not None:
        causes.append(str(error))
        error = error.__cause__
    assert any("can never admit a keyword" in text for text in causes)


# Every flow whose documents merge the committed edit overlay (``flow-profiles.json``).
EDIT_FLOWS = (
    "edit",
    "generate-edit",
    "followups",
    "edit-qwen",
    "edit-sdxl",
    "set-340-edit",
    "set-extra-edit",
)


@pytest.mark.parametrize("flow", EDIT_FLOWS)
def test_the_committed_edit_flows_are_refused_by_name(project: Path, flow: str) -> None:
    """Decision 706: the committed edit overlay keeps ``ledger``, so over the base that lists the
    stand-in authority the real loader refuses every edit flow with the named cause (no
    relaxation). The ``vlm`` judge is no way out on these flows: ``merged_vlm.mode on`` refuses
    it at load. The fixture's renderer reuse stand-in is undone here: the committed bytes."""

    (project / EDIT_OVERLAY).write_bytes((ROOT / EDIT_OVERLAY).read_bytes())
    spec = _spec_with_set_plans(project)
    _reports(project, spec)

    with pytest.raises(FlowProfileError, match=f"document {flow}-config was refused") as caught:
        vfp.render_flow(
            vfp.RenderContext(
                root=project, spec=spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, built={}
            ),
            flow,
        )
    causes: list[str] = []
    error: BaseException | None = caught.value
    while error is not None:
        causes.append(str(error))
        error = error.__cause__
    assert any(EDIT_LEDGER_AUTHORITY_CAUSE in text for text in causes)


@pytest.mark.parametrize("flow", UNLOADABLE_FLOWS)
def test_a_generate_and_edit_flow_has_no_loadable_composition(project: Path, flow: str) -> None:
    """Known limit (PM ruling R1): under the renderer reuse stand-in the edit part lists no
    authority, so generation retrieval ``auto`` is refused by name; with the committed edit
    overlay the 706 rule refuses it (``test_the_committed_edit_flows_are_refused_by_name``)."""

    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match=f"document {flow}-config was refused") as caught:
        vfp.render_flow(
            vfp.RenderContext(
                root=project, spec=spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, built={}
            ),
            flow,
        )
    assert any(GENERATION_REFUSAL in text for text in _causes(caught.value))


def test_every_flow_renders_a_profile_the_real_loader_accepts(project: Path) -> None:
    # Every loadable flow (``UNLOADABLE_FLOWS`` are asserted refused above).
    spec = _spec_with_set_plans(project)
    digests = _reports(project, spec)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=LOADABLE_FLOWS
    )
    assert [row["status"] for row in report["flows"]] == ["rendered"] * len(LOADABLE_FLOWS)
    assert {row["flow"] for row in report["flows"]} == set(LOADABLE_FLOWS)
    for row in report["flows"]:
        for path in row["documents"].values():
            assert (project / path).is_file()
    on_rows = [row for row in report["stages"] if row["state"] == "on"]
    assert on_rows and all(row["checked"] > 0 for row in on_rows)
    # The editor evidence points at this rental's report and carries its digest.
    config = yaml.safe_load(
        (project / spec.documents["generation-config"].output).read_text("utf-8")
    )
    bound = [r for r in spec.evidence["flux"] if r.report is not None]
    assert bound
    for row in bound:
        assert row.report is not None
        parent, _, leaf = row.path_key.rpartition(".")
        node = config
        for part in parent.split("."):
            node = node[part]
        assert node[leaf] == f"./{RUN_DIR}/{row.report}"
        assert node[vfp.sha_key(leaf)] == digests[row.report]


def test_hosted_profiles_read_with_the_local_vlm_and_carry_no_cloud_window(project: Path) -> None:
    """AUD-042 (decisions 262, 649): a rented host holds no cloud credential, so the hosted
    profiles carry no Claude block or window 649; the consumer's configured reader is the local
    L40S VLM (role ``audit``), and the decision-649 Haiku reader stays in the local-machine
    overlay ``configs/overlays/demo-8gb-store-reader.yaml``."""

    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    spec = _spec()
    _reports(project, spec)
    vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit", "generation"]
    )
    knowledge = load_runtime_settings(spec.documents["knowledge-service"].output, project)
    assert knowledge.settings.policy.allow_cloud is False
    assert knowledge.settings.claude is None
    for name in ("edit-config", "generation-config"):
        consumer = load_runtime_settings(spec.documents[name].output, project)
        assert consumer.settings.policy.allow_cloud is False
        # The base profile's disabled Claude section stays; no window 649 or reader role is set.
        assert consumer.settings.claude is not None and not consumer.settings.claude.enabled
        assert consumer.settings.claude.ledger.reader_window is None
        planner = consumer.settings.requirement_planner.language_fields.model_text_reader
        assert (planner.mode, planner.provider_id, planner.role) == ("judge", "local", "audit")
        reader = configured_store_transfer_policy(consumer, index=False)
        assert reader is not None and reader.provider_id == "local"
        # The configured VLM is the L40S one: the reader identity is read, not hard-wired.
        assert reader.reader_model_id == consumer.settings.vlm.descriptor("audit").model_id
    committed = (ROOT / "configs/overlays/demo-8gb-store-reader.yaml").read_text("utf-8")
    assert "store-transfer-649" in committed


def test_hosted_knowledge_inherits_the_selected_reader_for_both_flows(project: Path) -> None:
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    spec = _spec()
    _reports(project, spec)
    vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation", "edit"]
    )
    knowledge = load_runtime_settings(spec.documents["knowledge-service"].output, project)
    policy = configured_store_transfer_policy(knowledge, index=True)
    assert policy is not None
    assert knowledge.settings.vlm is None and knowledge.settings.vision is None
    for doc in ("generation-config", "edit-config"):
        consumer = load_runtime_settings(spec.documents[doc].output, project)
        assert configured_store_transfer_policy(consumer, index=False) == policy


def test_knowledge_binding_follows_the_named_reader_when_audit_selects_another_model(
    project: Path,
) -> None:
    spec = _spec()
    flow = spec.flows["generation"]
    runtime = vfp.build_document(project, spec.documents[flow.config_doc], base_config=BASE_CONFIG)
    bindings = runtime["vlm_role_backends"]
    audit = runtime["vlm_backends"][bindings["audit"]]
    runtime["vlm_backends"]["alternate_reader"] = {**audit, "model_id": "fixture-l40s-reader"}
    bindings["model_text_reader"] = "alternate_reader"
    shared = vfp.build_document(
        project, spec.documents["knowledge-service"], base_config=BASE_CONFIG
    )
    vfp._bind_knowledge_reader(shared, (runtime,))
    assert shared["knowledge"]["index"]["verification_reader_model_id"] == "fixture-l40s-reader"


@pytest.mark.parametrize(
    ("flow_id", "arm_id"), [("generation", None), ("edit", "add-editor-placed")]
)
def test_selected_reader_compiles_the_same_omitted_provider_as_the_loader(
    project: Path, flow_id: str, arm_id: str | None
) -> None:
    from image_correction.config import load_runtime_settings
    from image_correction.requirement_runtime import configured_store_transfer_policy

    spec = _spec()
    runtime_doc = spec.documents[spec.flows[flow_id].config_doc]
    for source in (BASE_CONFIG, *runtime_doc.overlays):
        path = project / source
        payload = yaml.safe_load(path.read_text("utf-8"))
        reader = (
            payload.get("requirement_planner", {})
            .get("language_fields", {})
            .get("model_text_reader", {})
        )
        if "provider_id" in reader:
            del reader["provider_id"]
            path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    _reports(project, spec)
    if arm_id is None:
        report = vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=[flow_id]
        )["flows"][0]
    else:
        report = vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    assert report["status"] == "rendered"
    output = report["documents"]["config"]
    composed = yaml.safe_load((project / output).read_text("utf-8"))
    assert (
        "provider_id" not in composed["requirement_planner"]["language_fields"]["model_text_reader"]
    )
    runtime = load_runtime_settings(output, project)
    policy = configured_store_transfer_policy(runtime, index=False)
    assert policy is not None and policy.provider_id == "local"


def test_reader_projection_refuses_an_explicit_provider_conflict(project: Path) -> None:
    spec = _spec()
    doc = spec.documents[spec.flows["generation"].config_doc]
    runtime = vfp.build_document(project, doc, base_config=BASE_CONFIG)
    runtime["requirement_planner"]["language_fields"]["model_text_reader"]["provider_id"] = "claude"
    with pytest.raises(FlowProfileError, match="consumer reader provider conflicts"):
        vfp._project_store_reader(runtime)


def test_reader_projection_keeps_explicit_off_without_a_role_binding(project: Path) -> None:
    spec = _spec()
    doc = spec.documents[spec.flows["generation"].config_doc]
    runtime = vfp.build_document(project, doc, base_config=BASE_CONFIG)
    runtime["requirement_planner"]["language_fields"]["model_text_reader"]["mode"] = "off"
    del runtime["vlm_role_backends"]["model_text_reader"]
    shared = vfp.build_document(
        project, spec.documents["knowledge-service"], base_config=BASE_CONFIG
    )
    shared["knowledge"]["index"]["transfer_reader"]["mode"] = "off"
    vfp._bind_knowledge_reader(shared, (runtime,))
    assert "verification_reader_model_id" not in shared["knowledge"]["index"]


def test_bad_reader_in_unselected_flow_does_not_block_or_replace_knowledge(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    edit_overlay = project / EDIT_OVERLAY
    edit = yaml.safe_load(edit_overlay.read_text("utf-8"))
    edit["vlm_role_backends"]["model_text_reader"] = "missing-test-reader"
    edit_overlay.write_text(yaml.safe_dump(edit, sort_keys=False), encoding="utf-8")
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"])
    shared = project / spec.documents["knowledge-service"].output
    before = shared.read_bytes()
    with pytest.raises(FlowProfileError, match="knowledge store reader binding refused"):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation", "edit"]
        )
    assert shared.read_bytes() == before


def test_an_arm_cannot_override_the_shared_store_reader_policy(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    arm_id = "add-editor-placed"
    path = project / spec.arms[arm_id].overlay
    arm = yaml.safe_load(path.read_text("utf-8"))
    arm.setdefault("requirement_planner", {}).setdefault("language_fields", {}).setdefault(
        "model_text_reader", {}
    )["timeout_seconds"] = 31.0
    path.write_text(yaml.safe_dump(arm, sort_keys=False), encoding="utf-8")
    with pytest.raises(FlowProfileError, match="knowledge store policy differs"):
        vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)


def test_a_missing_same_rental_report_makes_the_flow_not_run_and_writes_nothing(
    project: Path,
) -> None:
    spec = _spec()
    first = next(r.report for r in spec.evidence["flux"] if r.report)
    _reports(project, spec, skip=first)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
    )
    flow = report["flows"][0]
    assert flow["status"] == "not_run" and flow["reason"] == "missing_input"
    assert flow["missing_evidence"]
    assert not (project / spec.documents["generation-config"].output).exists()
    assert not (project / spec.documents["generation-preflight"].output).exists()


def test_a_missing_bound_plan_makes_the_edit_flow_not_run(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    (project / "data/r3-e2e-edit/bound/r3-vast-edit-plan.json").unlink()
    report = vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    flow = report["flows"][0]
    assert flow["status"] == "not_run" and flow["missing_plan"].endswith("r3-vast-edit-plan.json")
    assert report["stages_verified"] is False
    assert all(row["state"] == "not_run" for row in report["stages"])


def test_a_stage_whose_check_disagrees_with_the_profile_fails_closed(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    check = raw["stages"][0]["checks"][0]
    check["equals"] = "a value the profile does not hold"
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match="stage table disagrees"):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
        )


def test_a_stage_check_on_an_absent_path_fails_closed(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["stages"][0]["checks"][0]["path"] = "no.such.path"
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match="absent"):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
        )


def test_a_value_the_loader_refuses_removes_the_file_and_names_the_document(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["documents"]["generation-config"]["set"] = {"policy.surprise_key_that_is_unknown": "1"}
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(FlowProfileError):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
        )
    assert not (project / spec.documents["generation-config"].output).exists()


def test_a_non_default_set_value_is_applied_to_the_rendered_document(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["documents"]["dino-service"]["set"]["dino.resources.gpu_vram_budget_bytes"] = (
        "{0: 3221225472}"
    )
    spec = _spec(raw)
    _reports(project, spec)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"])
    written = yaml.safe_load((project / spec.documents["dino-service"].output).read_text("utf-8"))
    assert written["dino"]["resources"]["gpu_vram_budget_bytes"] == {0: 3221225472}


def test_run_dir_outside_runs_is_refused(project: Path) -> None:
    with pytest.raises(FlowProfileError):
        vfp.render_all(project, _spec(), base_config=BASE_CONFIG, run_dir="../outside")
    with pytest.raises(FlowProfileError):
        vfp.render_all(project, _spec(), base_config=BASE_CONFIG, run_dir=".tmp/x")


def test_unbound_evidence_rows_are_listed_not_hidden(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
    )
    expected = [r.row_id for r in spec.evidence["flux"] if r.report is None]
    assert report["flows"][0]["unbound_evidence"] == expected
    assert expected, "the spec must keep stating which rows have no producing step"


@pytest.mark.parametrize("arm", [False, True])
def test_qwen_http_uses_the_current_report_and_hashed_output_setting(
    project: Path, arm: bool
) -> None:
    from image_correction.config import load_runtime_settings

    raw = copy.deepcopy(RAW_SPEC)
    relative = "alternate-http/qwen21-http-qualification.json"
    next(row for row in raw["evidence"]["qwen"] if row["id"] == "qwen-http")["report"] = relative
    spec = _spec(raw)
    _reports(project, spec, skip=relative)
    historical = project / "runs/vast/earlier" / relative
    historical.parent.mkdir(parents=True)
    historical.write_bytes(b"old synthetic report")
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    selected = spec.arms["qwen-image-10"] if arm else None
    result = vfp.render_flow(ctx, "edit-qwen", arm=selected)
    assert result["status"] == "not_run" and result["missing_evidence"] == ["qwen-http"]
    config_path = (
        project / "configs/evaluation/vast-arm-qwen-image-10.local.yaml"
        if arm
        else project / spec.documents["edit-qwen-config"].output
    )
    assert not config_path.exists()
    digests = _reports(project, spec)
    result = vfp.render_flow(ctx, "edit-qwen", arm=selected)
    assert result["status"] == "rendered"
    runtime = load_runtime_settings(config_path, project)
    route = runtime.settings.editor.services["qwen-image"]
    assert route.http_qualification is not None
    assert route.http_qualification.output_directory == f"./{RUN_DIR}/alternate-http"
    assert route.http_evidence_path == f"./{RUN_DIR}/{relative}"
    assert route.http_evidence_sha256 == digests[relative]
    assert runtime.component_paths["editor_route:qwen-image:http_output"] == (
        project / RUN_DIR / "alternate-http"
    )


def test_qwen_http_renderer_refuses_a_hardlinked_historical_report(project: Path) -> None:
    spec = _spec()
    row = next(row for row in spec.evidence["qwen"] if row.row_id == "qwen-http")
    assert row.report is not None
    _reports(project, spec, skip=row.report)
    historical = project / "runs/vast/earlier" / row.report
    historical.parent.mkdir(parents=True)
    historical.write_bytes(b"historical proof")
    current = project / RUN_DIR / row.report
    current.parent.mkdir(parents=True)
    os.link(historical, current)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match="same-rental report is invalid"):
        vfp.render_flow(ctx, "edit-qwen")
    assert not (project / spec.documents["edit-qwen-config"].output).exists()


@pytest.mark.parametrize("problem", ["foreign-route", "duplicate", "undeclared", "wrong-name"])
def test_qwen_http_renderer_refuses_a_report_slot_that_differs_from_the_selected_route(
    project: Path, problem: str
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    rows = raw["evidence"]["qwen"]
    row = next(row for row in rows if row["id"] == "qwen-http")
    if problem == "foreign-route":
        row["path_key"] = "editor.services.flux2-klein.http_evidence_path"
    elif problem == "duplicate":
        rows.append({**row, "id": "qwen-http-other"})
    elif problem == "undeclared":
        rows.remove(row)
    else:
        row["report"] = "qwen-http/foreign.json"
    spec = _spec(raw)
    _reports(project, spec)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match=r"same-rental report|protocol file"):
        vfp.render_flow(ctx, "edit-qwen")
    assert not (project / spec.documents["edit-qwen-config"].output).exists()


@pytest.mark.parametrize("scope", ["flow", "inherited-arm", "arm-evidence", "arm-service"])
@pytest.mark.parametrize("evidence", [[], ["flux"]], ids=["empty", "replaced"])
def test_selected_qwen_reference_editor_requires_current_http_evidence(
    project: Path, scope: str, evidence: list[str]
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    flow = raw["flows"]["edit-qwen"]
    arm = raw["arms"]["qwen-image-10"]
    if scope == "arm-evidence":
        arm["evidence"] = evidence
    else:
        flow["evidence"] = evidence
    if scope == "arm-service":
        arm["services"] = flow["services"]
        flow["services"] = ["embedding", "knowledge", "flux"]
    spec = _spec(raw)
    _reports(project, spec, skip="qwen-http/qwen21-http-qualification.json")
    selected = spec.arms["qwen-image-10"] if scope != "flow" else None
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match="no unique same-rental report"):
        vfp.render_flow(ctx, "edit-qwen", arm=selected)
    config_path = (
        "configs/evaluation/vast-arm-qwen-image-10.local.yaml"
        if selected
        else spec.documents["edit-qwen-config"].output
    )
    assert not (project / config_path).exists()


@pytest.mark.parametrize("scope", ["flow", "arm-evidence", "arm-service"])
def test_qwen_http_proof_cannot_be_bound_to_an_unselected_editor(project: Path, scope: str) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    flow_id, arm_id = "edit", None
    if scope == "arm-evidence":
        arm_id = "flux-ref-1"
        raw["arms"]["flux-ref-1"]["evidence"] = ["flux", "qwen"]
    elif scope == "arm-service":
        flow_id, arm_id = "edit-qwen", "qwen-image-10"
        raw["arms"][arm_id]["services"] = raw["flows"]["edit"]["services"]
    else:
        raw["flows"]["edit"]["evidence"] = ["flux", "qwen"]
    spec = _spec(raw)
    _reports(project, spec)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match="requires one selected managed Qwen route"):
        vfp.render_flow(ctx, flow_id, arm=spec.arms[arm_id] if arm_id else None)


@pytest.mark.parametrize("arm", [False, True])
def test_unselected_qwen_reference_listener_does_not_compel_http_evidence(
    project: Path, arm: bool
) -> None:
    spec = _spec()
    _reports(project, spec, skip="qwen-http/qwen21-http-qualification.json")
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    result = vfp.render_flow(ctx, "edit", arm=spec.arms["flux-ref-1"] if arm else None)
    assert result["status"] == "rendered"


def test_selected_qwen_listener_without_references_does_not_need_an_http_row(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    # Keep the selected Qwen base, service and Images Edit rows. This test-only profile
    # disables references on both halves of the managed route.
    raw["evidence"]["qwen"] = [row for row in raw["evidence"]["qwen"] if row["id"] != "qwen-http"]
    base_path = project / BASE_CONFIG
    base = yaml.safe_load(base_path.read_text(encoding="utf-8"))
    base["editor"]["local_services"]["qwen-image"].update(
        reference_evaluation_enabled=False,
        reference_hard_limit=0,
        reference_soft_limit=0,
        max_total_reference_pixels=1,
    )
    base["editor"]["services"]["qwen-image"]["reference_evaluation_enabled"] = False
    base["editor"]["openai_images_routes"]["qwen-image-images-edit"]["max_reference_images"] = 0
    base_path.write_text(yaml.safe_dump(base, sort_keys=False), encoding="utf-8")
    spec = _spec(raw)
    _reports(project, spec, skip="qwen-http/qwen21-http-qualification.json")
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    assert vfp.render_flow(ctx, "edit-qwen")["status"] == "rendered"


@pytest.mark.parametrize("arm", [False, True])
@pytest.mark.parametrize("missing", ["qwen-service-capability", "qwen-service-concurrency"])
@pytest.mark.parametrize("problem", ["omitted", "null", "duplicate"])
def test_selected_qwen_http_proof_requires_its_current_base_and_service_rows(
    project: Path, arm: bool, missing: str, problem: str
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    row = next(row for row in raw["evidence"]["qwen"] if row["id"] == missing)
    if problem == "omitted":
        raw["evidence"]["qwen"].remove(row)
    elif problem == "null":
        row["report"] = None
    else:
        raw["evidence"]["qwen"].append({**row, "id": f"{missing}-duplicate"})
    spec = _spec(raw)
    _reports(project, spec)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match="no unique same-rental report"):
        vfp.render_flow(ctx, "edit-qwen", arm=spec.arms["qwen-image-10"] if arm else None)


@pytest.mark.parametrize("missing", ["qwen-service-capability", "qwen-service-concurrency"])
def test_selected_qwen_arm_binds_renamed_group_and_skips_missing_prerequisite(
    project: Path, missing: str
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["evidence"]["renamed-group"] = raw["evidence"]["qwen"]
    raw["arms"]["qwen-image-10"]["evidence"] = ["renamed-group"]
    spec = _spec(raw)
    row = next(row for row in spec.evidence["renamed-group"] if row.row_id == missing)
    _reports(project, spec, skip=row.report)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    selected = spec.arms["qwen-image-10"]
    result = vfp.render_flow(ctx, "edit-qwen", arm=selected)
    assert result["status"] == "not_run" and result["missing_evidence"] == [missing]
    _reports(project, spec)
    assert vfp.render_flow(ctx, "edit-qwen", arm=selected)["status"] == "rendered"


@settings(
    max_examples=16, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    arm=st.booleans(),
    group=st.text(alphabet="abc", min_size=1, max_size=8),
    selected_rows=st.sets(
        st.sampled_from(
            (
                "qwen-service-capability",
                "qwen-service-concurrency",
                "qwen-http",
                "qwen-images-edit-route",
            )
        )
    ),
)
def test_qwen_reference_proof_cannot_be_omitted_by_evidence_selection(
    project: Path, arm: bool, group: str, selected_rows: set[str]
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    name = f"selected-{group}"
    raw["evidence"][name] = [row for row in raw["evidence"]["qwen"] if row["id"] in selected_rows]
    if arm:
        raw["arms"]["qwen-image-10"]["evidence"] = [name]
    else:
        raw["flows"]["edit-qwen"]["evidence"] = [name]
    spec = _spec(raw)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    selected = spec.arms["qwen-image-10"] if arm else None
    required = {"qwen-service-capability", "qwen-service-concurrency", "qwen-http"}
    if required <= selected_rows:
        result = vfp.render_flow(ctx, "edit-qwen", arm=selected)
        assert result["status"] == "not_run" and required <= set(result["missing_evidence"])
    else:
        with pytest.raises(FlowProfileError, match="no unique same-rental report"):
            vfp.render_flow(ctx, "edit-qwen", arm=selected)
    config_path = (
        "configs/evaluation/vast-arm-qwen-image-10.local.yaml"
        if arm
        else spec.documents["edit-qwen-config"].output
    )
    assert not (project / config_path).exists()


@pytest.mark.parametrize("evidence", [[], ["qwen"]], ids=["omitted", "declared"])
def test_selected_external_qwen_profile_cannot_receive_flow_http_authority(
    project: Path, evidence: list[str]
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["services"]["qwen"]["config"] = BASE_CONFIG
    raw["flows"]["edit-qwen"]["evidence"] = evidence
    spec = _spec(raw)
    _reports(project, spec)
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    with pytest.raises(FlowProfileError, match="requires the rendered flow's editor profile"):
        vfp.render_flow(ctx, "edit-qwen")
    assert not (project / spec.documents["edit-qwen-config"].output).exists()


@given(
    route=st.text(alphabet="xyz-", min_size=1, max_size=10),
    rental=st.text(alphabet="abc./", min_size=1, max_size=20),
    report=st.text(alphabet="abc./", min_size=1, max_size=20),
)
def test_qwen_http_output_projection_cannot_escape_the_named_rental(
    route: str, rental: str, report: str
) -> None:
    original = {
        "http_qualification": {"output_directory": "./runs/old"},
        "http_evidence_path": "./runs/old/report.json",
    }
    document = {"editor": {"services": {route: original, "other": original}}}
    row = vfp.EvidenceRow(
        "qwen-http",
        f"editor.services.{route}.http_evidence_path",
        f"{report}/qwen21-http-qualification.json",
    )
    try:
        configured = vfp.bind_qwen_http_output(
            document, [row], f"runs/vast/{rental}", route_id=route
        )
    except FlowProfileError:
        assert document["editor"]["services"][route] == original
        return
    assert configured == f"./runs/vast/{rental}/{report}"
    assert len(configured.split("/")) == 5
    assert all(part not in {"", ".", ".."} for part in configured.split("/")[1:])
    assert document["editor"]["services"]["other"] is original
    assert original["http_qualification"]["output_directory"] == "./runs/old"


# ---------------------------------------------------------------------------------------
# Arms and comparison specs
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize("arm_id", REFUSED_ARMS)
def test_the_negation_ledger_arm_is_refused_by_name(
    project: Path, arm_id: str, committed: bool
) -> None:
    """The arm's own overlay restores ``refuse`` + ``ledger``: over the renderer stand-in (no
    authority) e1 refuses it; over the committed edit overlay (the base's listed stand-in
    authority) the 706 rule does. Its subject is negation, so it is never loaded."""

    if committed:
        (project / EDIT_OVERLAY).write_bytes((ROOT / EDIT_OVERLAY).read_bytes())
    spec = _spec()
    _reports(project, spec)
    with pytest.raises(FlowProfileError) as caught:
        vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    cause = EDIT_LEDGER_AUTHORITY_CAUSE if committed else EDIT_REFUSAL
    assert any(cause in text for text in _causes(caught.value))


@pytest.mark.parametrize("arm_id", [arm for arm in RUNNABLE_ARMS if arm not in REFUSED_ARMS])
def test_every_arm_renders_a_loadable_profile_on_a_truncated_plan(
    project: Path, arm_id: str
) -> None:
    spec = _spec()
    _reports(project, spec)
    result = vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    assert result["status"] == "rendered", result
    arm = spec.arms[arm_id]
    plan = json.loads((project / f"{spec.arm_plan_directory}/{arm_id}.json").read_text("utf-8"))
    assert len(plan["cases"]) == arm.cases
    assert plan["output_root"] == f"runs/r3-vast-arm-{arm_id}"
    assert result["output_dir"] == f"runs/r3-vast-arm-{arm_id}/vast-arm-{arm_id}"
    assert (project / result["documents"]["config"]).name == f"vast-arm-{arm_id}.local.yaml"


def test_an_arm_asking_for_more_cases_than_the_plan_has_is_refused(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    for arm in raw["arms"].values():
        if arm["group"] == "ref-verify":
            arm["cases"] = 10_000
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match="fewer than"):
        vfp.render_arm(project, spec, "refverify-off", base_config=BASE_CONFIG, run_dir=RUN_DIR)


def test_an_unknown_arm_is_refused(project: Path) -> None:
    with pytest.raises(FlowProfileError):
        vfp.render_arm(project, _spec(), "ghost", base_config=BASE_CONFIG, run_dir=RUN_DIR)


def test_an_arm_overlay_changes_only_its_own_values(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    main = yaml.safe_load((project / spec.documents["edit-config"].output).read_text("utf-8"))
    vfp.render_arm(project, spec, "add-editor-placed", base_config=BASE_CONFIG, run_dir=RUN_DIR)
    arm = yaml.safe_load(
        (project / "configs/evaluation/vast-arm-add-editor-placed.local.yaml").read_text("utf-8")
    )
    changed = [key for key in main if main[key] != arm[key]]
    overlay = yaml.safe_load((ROOT / spec.arms["add-editor-placed"].overlay).read_text("utf-8"))
    assert changed and set(changed) <= set(overlay), changed


def test_comparison_specs_use_the_flow_target_and_put_the_baseline_first(project: Path) -> None:
    spec = _spec()
    groups = {arm.group for arm in spec.arms.values()}
    for group in groups:
        document = vfp.comparison_spec(project, spec, group, base_config=BASE_CONFIG)
        arms = [a for a in spec.arms.values() if a.group == group]
        assert document["schema"] == "method-comparison-spec/1"
        assert document["latency_target_seconds"] == spec.flows[arms[0].flow].latency_target_seconds
        baseline = next(a for a in arms if a.role in {"baseline", "standalone"})
        first = document["runs"][0]
        if baseline.reuse_flow_run is None:
            assert first["run_directory"].endswith(f"vast-arm-{baseline.arm_id}")
            assert "case_ids" not in first
        else:
            main = spec.flows[baseline.reuse_flow_run]
            assert first["run_directory"].endswith(f"/{main.run_id}")
            assert "vast-arm-" not in first["run_directory"]
            assert len(first["case_ids"]) == baseline.cases
        assert len(document["runs"]) == len(arms)
    with pytest.raises(FlowProfileError):
        vfp.comparison_spec(project, spec, "ghost", base_config=BASE_CONFIG)


@pytest.mark.parametrize(
    ("arm_id", "run_directory"),
    [
        ("placement-primary-only", "runs/r3-vast-edit-flux/vast-edit"),
        ("add-boxes", "runs/r3-vast-edit-flux/vast-edit"),
        ("relative-cross-check", "runs/r3-vast-edit-flux/vast-edit"),
        ("refverify-on", "runs/r3-vast-generation/vast-generation"),
    ],
)
def test_a_reused_baseline_reads_the_first_cases_of_the_main_flow_run(
    project: Path, arm_id: str, run_directory: str
) -> None:
    spec = _spec()
    arm = spec.arms[arm_id]
    assert arm.reuse_flow_run == arm.flow and arm.role == "baseline"
    document = vfp.comparison_spec(project, spec, arm.group, base_config=BASE_CONFIG)
    entry = document["runs"][0]
    plan = json.loads((project / spec.flows[arm.flow].plan).read_text("utf-8"))
    expected = [case["case_id"] for case in plan["cases"][: arm.cases]]
    assert entry["run_directory"] == run_directory
    assert entry["case_ids"] == expected == vfp.arm_case_ids(project, spec, arm)
    assert len(expected) == arm.cases < len(plan["cases"])
    # The variant arm of the group keeps its own run and has no case selection.
    assert all("case_ids" not in run for run in document["runs"][1:])


def test_a_reused_baseline_whose_overlay_changes_the_profile_is_refused(project: Path) -> None:
    spec = _spec()
    arm = spec.arms["add-boxes"]
    vfp.check_reused_baseline(project, spec, arm, BASE_CONFIG)
    raw = copy.deepcopy(RAW_SPEC)
    # The variant overlay of the same flow stands in for a baseline overlay that changes values.
    raw["arms"]["add-boxes"]["overlay"] = RAW_SPEC["arms"]["add-editor-placed"]["overlay"]
    changed = _spec(raw)
    with pytest.raises(FlowProfileError, match="cannot reuse the main run"):
        vfp.check_reused_baseline(project, changed, changed.arms["add-boxes"], BASE_CONFIG)
    with pytest.raises(FlowProfileError, match="cannot reuse the main run"):
        vfp.comparison_spec(project, changed, arm.group, base_config=BASE_CONFIG)


@pytest.mark.parametrize("arm_id", REUSED_ARMS)
def test_a_reused_baseline_has_no_run_profile_listener_or_key(project: Path, arm_id: str) -> None:
    spec = _spec()
    arm = spec.arms[arm_id]
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match="reuses the main run"):
        vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    with pytest.raises(FlowProfileError, match="reuses the main run"):
        vfp.flow_service_table(spec, arm.flow, arm_id)
    with pytest.raises(FlowProfileError, match="reuses the main run"):
        vfp.flow_key_files(project, spec, arm.flow, arm_id)
    assert not (project / f"configs/evaluation/vast-arm-{arm_id}.local.yaml").exists()


def test_the_committed_spec_reuses_four_baselines_and_defines_twelve_runnable_arms() -> None:
    spec = _spec()
    assert REUSED_ARMS == [
        "add-boxes",
        "placement-primary-only",
        "refverify-on",
        "relative-cross-check",
    ]
    assert len(RUNNABLE_ARMS) == 12 and len(spec.arms) == 16
    # Decision 507: the Qwen-Image and SDXL arms are standalone 10-case groups of their own flow.
    for arm_id, flow in (("qwen-image-10", "edit-qwen"), ("sdxl-10", "edit-sdxl")):
        arm = spec.arms[arm_id]
        assert (arm.flow, arm.role, arm.cases, arm.reuse_flow_run) == (flow, "standalone", 10, None)
        assert [a.arm_id for a in spec.arms.values() if a.group == arm.group] == [arm_id]
    for arm in spec.arms.values():
        if arm.role == "standalone":
            continue
        if arm.reuse_flow_run is not None:
            assert arm.role == "baseline" and arm.reuse_flow_run == arm.flow
            # The group's variant arm runs in the same flow and with the same first cases.
            variants = [a for a in spec.arms.values() if a.group == arm.group and a is not arm]
            assert variants and all(v.flow == arm.flow and v.cases == arm.cases for v in variants)


@pytest.mark.parametrize(
    "mutate",
    [
        lambda body: body.update(reuse_flow_run="ghost"),
        lambda body: body.update(reuse_flow_run="generation"),
        lambda body: body.update(reuse_flow_run=7),
        lambda body: body.update(role="variant"),
        lambda body: body.pop("reuse_flow_run"),
    ],
)
def test_a_malformed_reuse_flow_run_is_refused(mutate: Any) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    mutate(raw["arms"]["add-boxes"])
    with pytest.raises(FlowProfileError):
        _spec(raw)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda arms: arms["sdxl-10"].update(group="qwen-image-edit"), "standalone arm and other"),
        (
            lambda arms: arms["add-editor-placed"].update(group="sdxl-edit"),
            "standalone arm and other|needs a baseline",
        ),
        (lambda arms: arms["sdxl-10"].update(reuse_flow_run="edit-sdxl"), "not a baseline"),
        (lambda arms: arms["sdxl-10"].update(role="variant"), "needs a baseline"),
        (lambda arms: arms["sdxl-10"].update(role="solo"), "baseline, variant or standalone"),
    ],
)
def test_a_standalone_arm_is_a_group_of_one_and_nothing_else(mutate: Any, message: str) -> None:
    """Decision 507: only a lone arm may be standalone; the role is not a way around the rules."""

    _spec(copy.deepcopy(RAW_SPEC))
    raw = copy.deepcopy(RAW_SPEC)
    mutate(raw["arms"])
    with pytest.raises(FlowProfileError, match=message):
        _spec(raw)


def test_comparison_specs_are_accepted_by_the_report_reader(project: Path) -> None:
    from image_correction.method_comparison import read_spec
    from image_correction.paths import ProjectPaths

    spec = _spec()
    for group in {arm.group for arm in spec.arms.values()}:
        document = vfp.comparison_spec(project, spec, group, base_config=BASE_CONFIG)
        target = project / "runs" / f"{group}.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document), encoding="utf-8")
        parsed, _ = read_spec(ProjectPaths(project), f"runs/{group}.json")
        assert parsed.latency_target_seconds == document["latency_target_seconds"]
        expected = document["runs"][0].get("case_ids")
        assert parsed.runs[0].case_ids == (tuple(expected) if expected else None)


# ---------------------------------------------------------------------------------------
# Listeners and keys
# ---------------------------------------------------------------------------------------


def test_the_listener_table_names_port_health_serve_kind_and_profile() -> None:
    spec = _spec()
    rows = vfp.flow_service_table(spec, "generate-edit")
    assert [row["service_id"] for row in rows] == [
        "embedding",
        "knowledge",
        "dino",
        "flux",
        "correction",
    ]
    by_id = {row["service_id"]: row for row in rows}
    assert by_id["correction"]["health_path"] == "/health/live"
    assert (
        by_id["flux"]["serve"] == "editor-serve"
        and by_id["flux"]["service_name"] == "flux2-klein-editor"
    )
    assert by_id["flux"]["config"] == "configs/evaluation/vast-flow-generate-edit.local.yaml"
    arm_rows = vfp.flow_service_table(spec, "edit", "placement-replan")
    assert [row["service_id"] for row in arm_rows] == ["embedding", "knowledge", "flux", "qwen"]
    assert all(
        row["config"] == "configs/evaluation/vast-arm-placement-replan.local.yaml"
        for row in arm_rows
        if row["service_id"] in ("flux", "qwen")
    )


def test_listener_ports_are_distinct() -> None:
    spec = _spec()
    ports = [service.port for service in spec.services.values()]
    assert len(set(ports)) == len(ports)


def test_only_generated_service_keys_are_listed_and_never_a_cloud_key(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    # Known limit (PM ruling R1): generate-edit cannot render, so the key files are checked on
    # the two flows it merges (generation and edit); its refusal is asserted by name above.
    vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation", "edit"]
    )
    for flow in ("generation", "edit"):
        keys = vfp.flow_key_files(project, spec, flow)
        assert keys and set(keys) <= set(spec.generated_key_files)
        assert not any("claude" in key or "gemini" in key or "huggingface" in key for key in keys)


@pytest.mark.parametrize("flow_id", ["generation", "edit"])
def test_hosted_preflight_passes_the_committed_flow_with_cloud_disabled_on_a_clean_host(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flow_id: str,
) -> None:
    """AUD-042: the committed hosted flow reads with the local VLM, so decision-262 preflight
    (cloud off, no provider credential on the host) passes instead of refusing the profile."""

    from image_correction.vast_host import foreign_credential_findings

    spec = _spec()
    _reports(project, spec)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=[flow_id]
    )
    assert report["stages_verified"]
    assert foreign_credential_findings(project, {}, ()) == []
    # A clean rented host: the developer machine's own environment is not the host's.
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    argv = ["--project-root", str(project), "services", "--flow", flow_id, "--validate-bindings"]
    assert vfp.main(argv) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert captured.out
    # The check is live: the same rendered document with the cloud policy on is refused.
    target = project / spec.documents[spec.flows[flow_id].config_doc].output
    document = yaml.safe_load(target.read_text("utf-8"))
    document["policy"]["allow_cloud"] = True
    target.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert vfp.main(argv) == 2
    assert f"{flow_id}-config: a hosted Vast flow requires" in capsys.readouterr().err


def test_hosted_preflight_accepts_a_clean_config_and_refuses_a_foreign_environment(
    project: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import vast_host

    flow_id = "set-count-verify"
    spec = _spec()
    target = project / spec.documents[spec.flows[flow_id].config_doc].output
    target.write_bytes((project / BASE_CONFIG).read_bytes())
    argv = ["--project-root", str(project), "services", "--flow", flow_id, "--validate-bindings"]
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    assert vfp.main(argv) == 0
    assert capsys.readouterr().err == ""

    # A foreign variable name is disallowed even when the value is a dummy.
    monkeypatch.setattr(vfp.os, "environ", {vast_host.FOREIGN_ENV_PREFIXES[0]: "test-only"})
    assert vfp.main(argv) == 2
    assert "the rented host credential check found a foreign credential" in capsys.readouterr().err


@pytest.mark.parametrize("flow_id", ["generation", "edit"])
def test_hosted_preflight_passes_and_checks_the_knowledge_service_cloud_policy(
    project: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    flow_id: str,
) -> None:
    spec = _spec()
    _reports(project, spec)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=[flow_id])
    monkeypatch.setattr(vfp, "os", SimpleNamespace(environ={}))
    argv = ["--project-root", str(project), "services", "--flow", flow_id, "--validate-bindings"]
    assert vfp.main(argv) == 0
    assert capsys.readouterr().err == ""
    # The check is live: a knowledge service document with the cloud policy on is refused.
    service = project / spec.documents["knowledge-service"].output
    document = yaml.safe_load(service.read_text("utf-8"))
    document["policy"]["allow_cloud"] = True
    service.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    assert vfp.main(argv) == 2
    assert "knowledge-service: a hosted Vast flow requires" in capsys.readouterr().err


def test_hosted_preflight_refuses_stale_reader_before_credential_checks(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = _spec()
    _reports(project, spec)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    vfp.render_arm(project, spec, "add-editor-placed", base_config=BASE_CONFIG, run_dir=RUN_DIR)
    shared = project / spec.documents["knowledge-service"].output
    payload = yaml.safe_load(shared.read_text("utf-8"))
    payload["knowledge"]["index"]["verification_reader_model_id"] = "wrong-model"
    shared.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")

    def unexpected_credentials(*_args: object) -> None:
        raise AssertionError("credential inspection preceded reader policy parity")

    monkeypatch.setattr(vfp, "foreign_credential_findings", unexpected_credentials)
    for arm_id in (None, "add-editor-placed"):
        rows = vfp.flow_service_table(spec, "edit", arm_id)
        with pytest.raises(FlowProfileError, match="knowledge store reader policy differs"):
            vfp.validate_hosted_flow_policy(project, spec, "edit", arm_id, rows)


@pytest.mark.parametrize(("source", "arm_id"), [("direct", None), ("named", "add-editor-placed")])
def test_render_and_prelaunch_check_the_selected_knowledge_listener(
    project: Path, monkeypatch: pytest.MonkeyPatch, source: str, arm_id: str | None
) -> None:
    spec = _spec()
    _reports(project, spec)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    original_doc = spec.documents["knowledge-service"]
    original = project / original_doc.output
    selected_path = "configs/evaluation/vast-selected-knowledge.local.yaml"
    selected = project / selected_path
    matching = original.read_bytes()
    raw = copy.deepcopy(RAW_SPEC)
    alternative = "selected-knowledge"
    service = raw["services"]["knowledge"]
    if source == "named":
        alternative_port = max(item["port"] for item in raw["services"].values()) + 1
        alternative_key = ".secrets/knowledge-correction-arm-fixture.api-key"
        principal_key_path = "knowledge.auto_bundle.principals.correction_retrieval.api_key_file"
        raw["generated_key_files"].append(alternative_key)
        raw["documents"][alternative] = {
            **raw["documents"]["knowledge-service"],
            "output": selected_path,
            "set": {
                **raw["documents"]["knowledge-service"]["set"],
                "knowledge.api.port": str(alternative_port),
                principal_key_path: alternative_key,
            },
        }
        raw["services"][alternative] = {
            **service,
            "config": alternative,
            "port": alternative_port,
        }
        raw["arms"][arm_id]["services"] = [
            alternative if name == "knowledge" else name
            for name in raw["flows"]["edit"]["services"]
        ]
    else:
        service["config"] = selected_path
        selected.write_bytes(matching)
        original.unlink()
    spec = _spec(raw)
    if arm_id is None:
        assert (
            vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])[
                "flows"
            ][0]["status"]
            == "rendered"
        )
        assert not original.exists()
    else:
        with pytest.raises(FlowProfileError, match=r"correction\.references\.knowledge\.base_url"):
            vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
        assert not selected.exists()
        overlay_path = project / spec.arms[arm_id].overlay
        overlay = yaml.safe_load(overlay_path.read_text("utf-8"))
        override = overlay.setdefault("correction", {}).setdefault("references", {})
        override.setdefault("knowledge", {}).update(
            {
                "base_url": f"http://127.0.0.1:{alternative_port}",
                "api_key_file": alternative_key,
            }
        )
        overlay_path.write_text(yaml.safe_dump(overlay, sort_keys=False), encoding="utf-8")
        assert (
            vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)[
                "status"
            ]
            == "rendered"
        )
        assert selected.exists()
        assert original.read_bytes() == matching

    rows = vfp.flow_service_table(spec, "edit", arm_id)
    assert next(row["config"] for row in rows if row["serve"] == "knowledge-serve") == selected_path
    vfp.validate_listener_bindings(project, rows)
    monkeypatch.setattr(vfp, "foreign_credential_findings", lambda *_args: ())
    vfp.validate_hosted_flow_policy(project, spec, "edit", arm_id, rows)
    assert vfp.flow_key_files(project, spec, "edit", arm_id)

    def unexpected_credentials(*_args: object) -> None:
        raise AssertionError("credential inspection preceded endpoint parity")

    monkeypatch.setattr(vfp, "foreign_credential_findings", unexpected_credentials)
    matching_service = selected.read_bytes()
    wrong_service = yaml.safe_load(matching_service)
    wrong_service["knowledge"]["api"]["bind_host"] = "::1"
    selected.write_text(yaml.safe_dump(wrong_service, sort_keys=False), encoding="utf-8")
    with pytest.raises(FlowProfileError, match=r"correction\.references\.knowledge\.base_url"):
        vfp.validate_hosted_flow_policy(project, spec, "edit", arm_id, rows)
    selected.write_bytes(matching_service)

    if arm_id is not None:
        runtime_path = project / vfp.arm_output(f"vast-arm-{arm_id}", "config")
        matching_runtime = runtime_path.read_bytes()
        wrong_runtime = yaml.safe_load(matching_runtime)
        wrong_runtime["correction"]["references"]["knowledge"]["base_url"] = (
            f"http://127.0.0.1:{service['port']}"
        )
        runtime_path.write_text(yaml.safe_dump(wrong_runtime, sort_keys=False), encoding="utf-8")

        with pytest.raises(FlowProfileError, match=r"correction\.references\.knowledge\.base_url"):
            vfp.validate_hosted_flow_policy(project, spec, "edit", arm_id, rows)
        runtime_path.write_bytes(matching_runtime)
    # The old default is unrelated even when valid. A stale selected listener must still refuse.
    original.write_bytes(matching)
    stale = yaml.safe_load(selected.read_text("utf-8"))
    stale["knowledge"]["index"]["verification_reader_model_id"] = "stale-selected-reader"
    selected.write_text(yaml.safe_dump(stale, sort_keys=False), encoding="utf-8")
    with pytest.raises(FlowProfileError, match="knowledge store reader policy differs"):
        vfp.validate_hosted_flow_policy(project, spec, "edit", arm_id, rows)
    with pytest.raises(FlowProfileError, match="knowledge store reader policy differs"):
        if arm_id is None:
            vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
        else:
            vfp.render_arm(project, spec, arm_id, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    assert original.read_bytes() == matching


@pytest.mark.parametrize("url", ["https://127.0.0.1:8092", "http://127.0.0.2:8092"])
def test_generation_listener_binding_refuses_wrong_scheme_or_bind_before_publish(
    project: Path, url: str
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["documents"]["generation-config"]["set"][
        "generation_pipeline.retrieval.knowledge.base_url"
    ] = url
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(
        FlowProfileError, match=r"generation_pipeline\.retrieval\.knowledge\.base_url"
    ):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
        )
    assert not (project / spec.documents["knowledge-service"].output).exists()


def test_both_active_clients_must_match_and_inactive_endpoints_are_ignored() -> None:
    def client(url: str) -> dict:
        return {"mode": "auto", "knowledge": {"base_url": url, "allow_remote_endpoint": False}}

    references = client("http://127.0.0.1:18092")
    retrieval = client("https://[::1]:18093")
    runtime = {
        "correction": {"references": references},
        "generation_pipeline": {"enabled": True, "retrieval": retrieval},
        "knowledge": {"api": {"bind_host": "127.0.0.2", "port": 19}},
    }
    listeners = {
        "edit": (18092, {"bind_host": "127.0.0.1", "tls": {"mode": "none"}}),
        "generation": (18093, {"bind_host": "::", "tls": {"mode": "service"}}),
    }
    assert vfp._routed_knowledge_paths(vfp._active_knowledge_endpoints(runtime), listeners) == {
        "edit",
        "generation",
    }
    assert vfp._routed_knowledge_paths(vfp._active_knowledge_endpoints(runtime), {}) == set()
    retrieval["knowledge"]["base_url"] = "https://[::1]:18092"
    with pytest.raises(
        FlowProfileError, match=r"generation_pipeline\.retrieval\.knowledge\.base_url"
    ):
        vfp._routed_knowledge_paths(vfp._active_knowledge_endpoints(runtime), listeners)
    runtime["generation_pipeline"]["enabled"] = False
    assert vfp._routed_knowledge_paths(vfp._active_knowledge_endpoints(runtime), listeners) == {
        "edit"
    }
    references["mode"] = "off"
    assert vfp._active_knowledge_endpoints(runtime) == {}
    assert vfp._routed_knowledge_paths({}, listeners) == set(listeners)


@pytest.mark.parametrize(
    "endpoint",
    [
        "correction.references.knowledge.base_url",
        "generation_pipeline.retrieval.knowledge.base_url",
    ],
)
def test_combined_flow_refuses_either_active_client_mismatch_without_publishing(
    project: Path, endpoint: str
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    unused_port = max(item["port"] for item in raw["services"].values()) + 1
    raw["documents"]["generate-edit-config"]["set"][endpoint] = f"http://127.0.0.1:{unused_port}"
    spec = _spec(raw)
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match=re.escape(endpoint)):
        vfp.render_all(
            project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generate-edit"]
        )
    assert not (project / spec.documents["knowledge-service"].output).exists()


def test_knowledge_listener_binding_recognizes_literal_addresses_and_requires_direct_protocol():
    local = 18092
    assert vfp._knowledge_endpoint_matches(
        ("https", "192.0.2.7", local), local, {"bind_host": "192.0.2.7", "tls": {"mode": "service"}}
    )
    assert vfp._knowledge_endpoint_matches(
        ("http", "127.0.0.1", local), local, {"bind_host": "127.0.0.1", "tls": {"mode": "proxy"}}
    )
    assert not vfp._knowledge_endpoint_matches(
        ("https", "127.0.0.1", local), local, {"bind_host": "127.0.0.1", "tls": {"mode": "proxy"}}
    )
    assert not vfp._knowledge_endpoint_matches(
        ("https", "localhost", local), local, {"bind_host": "127.0.0.1", "tls": {"mode": "service"}}
    )


def test_named_knowledge_document_can_be_selected_outside_the_flow_build_list(
    project: Path,
) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["edit"]["service_documents"].remove("knowledge-service")
    spec = _spec(raw)
    _reports(project, spec)
    report = vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    assert report["flows"][0]["status"] == "rendered"
    assert report["services"]["knowledge-service"] == spec.documents["knowledge-service"].output


# ---------------------------------------------------------------------------------------
# GPU roster (AUD-PERF-002): the members that share the rented card are admitted against it
# ---------------------------------------------------------------------------------------

DINO_FLOWS = (
    "generation",
    "generate-edit",
    "followups",
    "set-340-generation",
    "set-extra-generation",
)
CARD_BYTES = 48_305_799_168  # configs/hosts/l40s.example.yaml, GPU 0 vram_total_bytes


def _roster(project: Path, flow_id: str, spec: vfp.FlowProfileSpec | None = None) -> dict[str, Any]:
    """The admitted roster of one flow over the fixture's rendered base (no files written)."""

    spec = spec or _spec()
    ctx = vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {})
    built = vfp.build_document(
        project, spec.documents[spec.flows[flow_id].config_doc], base_config=BASE_CONFIG
    )
    return vfp.check_gpu_roster(ctx, flow_id, built)


def test_every_flow_names_its_gpu_members_and_the_vlm_is_in_every_roster() -> None:
    spec = _spec()
    assert set(spec.gpu_roster.members) >= {"vlm", "concept-pool", "dino", "flux"}
    for flow in spec.flows.values():
        assert "vlm" in flow.gpu_members, flow.flow_id
        assert ("dino" in flow.gpu_members) == (flow.flow_id in DINO_FLOWS), flow.flow_id
    # A time-shared member names its handoff; no member is co-resident without a budget.
    assert all(
        (member.handoff is not None) == (member.share == "time_shared")
        for member in spec.gpu_roster.members.values()
    )


@pytest.mark.parametrize("flow_id", sorted(FLOWS - set(DINO_FLOWS)))
def test_a_flow_without_dino_fits_the_card_with_the_idle_contexts_counted(
    project: Path, flow_id: str
) -> None:
    admitted = _roster(project, flow_id)
    assert admitted["vram_total_bytes"] == CARD_BYTES
    # The VLM phase (budget + reserve, from its profile) plus what the idle members keep resident.
    reserve = 1_073_741_824  # gpu_reserve_bytes of vlm-l40s.example.yaml
    assert admitted["members"]["vlm"]["need_bytes"] == (
        VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES + reserve
    )
    assert admitted["time_shared_peak_bytes"] <= CARD_BYTES


def test_the_committed_dino_flow_rosters_are_refused_by_the_card_figure(project: Path) -> None:
    """Tripwire for the current state (AUD-PERF-002), not a goal.

    The VLM phase (45 GB budget + 1 GiB reserve) plus the idle CUDA contexts of the restorer,
    reranker and DINO (1 GiB reserve each, ``allocator_zero`` release proofs) exceed the L40S by
    ``VLM_ROSTER_SHORTFALL_BYTES``. Every figure is unmeasured until the L40S run; lowering the VLM
    budget, a DINO reserve or DINO's placement is the user's deployment choice (PM decision
    pending user review). The test fails, and goes, the day the committed figures fit.
    """

    (project / VLM_PROFILE).write_bytes((ROOT / VLM_PROFILE).read_bytes())
    for flow_id in DINO_FLOWS:
        with pytest.raises(FlowProfileError, match=rf"does not fit GPU 0 \({CARD_BYTES} B\)"):
            _roster(project, flow_id)
    # The shortfall is exactly the lowered fixture's figure: it fits with zero headroom.
    (project / VLM_PROFILE).write_text(
        (project / VLM_PROFILE)
        .read_text("utf-8")
        .replace(
            f"0: {VLM_COMMITTED_BUDGET}", f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES}"
        ),
        encoding="utf-8",
    )
    assert _roster(project, "generation")["time_shared_peak_bytes"] == CARD_BYTES
    (project / VLM_PROFILE).write_text(
        (project / VLM_PROFILE)
        .read_text("utf-8")
        .replace(
            f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES}",
            f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES + 1}",
        ),
        encoding="utf-8",
    )
    with pytest.raises(FlowProfileError, match="does not fit GPU 0"):
        _roster(project, "generation")


def test_a_non_default_vlm_budget_changes_the_admitted_roster(project: Path) -> None:
    # Override: the figure is read from the profile, not copied into the spec.
    before = _roster(project, "edit")["members"]["vlm"]["need_bytes"]
    profile = project / VLM_PROFILE
    profile.write_text(
        profile.read_text("utf-8").replace(
            f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES}", "0: 30000000000"
        ),
        encoding="utf-8",
    )
    after = _roster(project, "edit")["members"]["vlm"]["need_bytes"]
    reserve = 1_073_741_824  # gpu_reserve_bytes of vlm-l40s.example.yaml
    assert (before, after) == (
        VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES + reserve,
        30_000_000_000 + reserve,
    )


@pytest.mark.parametrize("flow_id", ["edit", "generation"])
def test_an_over_budget_roster_is_refused_at_render_and_writes_no_document(
    project: Path, flow_id: str
) -> None:
    spec = _spec()
    _reports(project, spec)
    profile = project / VLM_PROFILE
    profile.write_text(
        profile.read_text("utf-8").replace(
            f"0: {VLM_COMMITTED_BUDGET - VLM_ROSTER_SHORTFALL_BYTES}", "0: 48000000000"
        ),
        encoding="utf-8",
    )
    with pytest.raises(FlowProfileError, match="does not fit GPU 0"):
        vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=[flow_id])
    assert not (project / spec.documents[spec.flows[flow_id].preflight_doc].output).exists()


def test_a_roster_with_co_resident_budgets_over_the_card_is_refused(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    members = raw["gpu_roster"]["members"]
    # Both resident together, as the audit found them: 45 GB VLM + the pool's 12 GiB = 53.9 GiB
    # against 48.3 GB (the VLM budget is read from the spec's own ``vlm_members`` row).
    members["concept-pool"].update(share="budgeted", handoff=None, host_kinds=[], idle="model")
    members["vlm"].update(
        share="budgeted",
        handoff=None,
        host_kinds=[],
        form="bytes",
        idle="model",
        reserve_bytes=0,
        source={
            "doc": None,
            "file": "configs/vast/flow-profiles.json",
            "path": "vlm_members.l40s.vram_budget_bytes",
        },
    )
    spec = vfp.parse_spec(raw)
    with pytest.raises(FlowProfileError, match="does not fit GPU 0"):
        _roster(project, "edit", spec)
    # The same two members time-shared under a declared handoff fit: that is the committed form.
    assert _roster(project, "edit")["time_shared_peak_bytes"] <= CARD_BYTES


def test_a_roster_row_that_contradicts_its_profile_is_refused(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["gpu_roster"]["members"]["vlm"]["share"] = "budgeted"
    raw["gpu_roster"]["members"]["vlm"]["handoff"] = None
    raw["gpu_roster"]["members"]["vlm"]["host_kinds"] = []
    with pytest.raises(FlowProfileError, match="declares share budgeted but its profile says"):
        _roster(project, "edit", vfp.parse_spec(raw))


def test_a_host_lease_handoff_needs_the_member_in_the_host_file(project: Path) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["gpu_roster"]["members"]["reranker"]["host_kinds"] = ["not-in-the-host-file"]
    with pytest.raises(FlowProfileError, match="handoff host_lease needs"):
        _roster(project, "edit", vfp.parse_spec(raw))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda raw: raw["gpu_roster"]["members"].clear(),
        lambda raw: raw["gpu_roster"].update(gpu=-1),
        lambda raw: raw["gpu_roster"].update(gpu=True),
        lambda raw: raw["gpu_roster"].update(extra=1),
        lambda raw: raw["gpu_roster"]["members"]["vlm"].update(share="exclusive"),
        lambda raw: raw["gpu_roster"]["members"]["vlm"].update(handoff=None),
        lambda raw: raw["gpu_roster"]["members"]["vlm"].update(host_kinds=[]),
        lambda raw: raw["gpu_roster"]["members"]["vlm"].update(form="other"),
        lambda raw: raw["gpu_roster"]["members"]["vlm"].update(idle="none"),
        lambda raw: raw["gpu_roster"]["members"]["concept-pool"].update(idle="always"),
        lambda raw: raw["gpu_roster"]["members"]["concept-pool"].update(reserve_bytes=-1),
        lambda raw: raw["gpu_roster"]["members"]["concept-pool"].update(idle=None),
        lambda raw: raw["gpu_roster"]["members"]["vlm"]["source"].update(doc="dino-service"),
        lambda raw: raw["gpu_roster"]["members"]["vlm"]["source"].update(file="/etc/passwd"),
        lambda raw: raw["gpu_roster"]["members"]["dino"]["source"].update(doc="no-such-document"),
        lambda raw: raw["flows"]["edit"].update(gpu_members=["no-such-member"]),
        lambda raw: raw["flows"]["edit"].update(gpu_members=["vlm", "vlm"]),
        lambda raw: raw["flows"]["edit"].pop("gpu_members"),
        lambda raw: raw["gpu_roster"].pop("host_file"),
    ],
)
def test_a_malformed_gpu_roster_is_refused(mutate: Any) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    mutate(raw)
    with pytest.raises(FlowProfileError):
        vfp.parse_spec(raw)


@pytest.mark.parametrize("flow_id", ["generation", "edit"])
def test_a_hosted_document_that_asks_for_the_cloud_is_refused_at_render(
    project: Path, flow_id: str
) -> None:
    """Decision 262: the render refuses a hosted runtime document with ``allow_cloud`` true."""

    spec = _spec()
    _reports(project, spec)
    overlay = project / f"configs/overlays/vast-{flow_id}.yaml"
    document = yaml.safe_load(overlay.read_text("utf-8"))
    document["policy"]["allow_cloud"] = True
    overlay.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    with pytest.raises(FlowProfileError, match=f"document {flow_id}-config was refused") as caught:
        vfp.render_flow(vfp.RenderContext(project, spec, BASE_CONFIG, RUN_DIR, {}), flow_id)
    assert any("allow_cloud=false" in text for text in _causes(caught.value))


# ---------------------------------------------------------------------------------------
# Sets: registered plans by reference with a hash, unfrozen proposals for the rest
# ---------------------------------------------------------------------------------------


def test_all_four_sets_are_pinned_by_hash_and_the_extra_sets_are_the_frozen_plans() -> None:
    spec = _spec()
    for flow_id in ("set-340-generation", "set-340-edit"):
        flow = spec.flows[flow_id]
        assert flow.plan.startswith("runs/r3-gpu4/20261017-w4/plans/")
        assert flow.plan_sha256 and len(flow.plan_sha256) == 64
    for flow_id in ("set-extra-generation", "set-extra-edit"):
        flow = spec.flows[flow_id]
        # Decision 496: the frozen plan is committed and pinned; the proposal stays as history.
        assert "proposal" not in flow.plan and (ROOT / flow.plan).is_file()
        assert flow.plan_sha256 == hashlib.sha256((ROOT / flow.plan).read_bytes()).hexdigest()
        assert flow.plan_variant is None
    assert "runs/r3-gpu4/20261017-w4/plans" in {entry.path for entry in spec.transfer}


def test_a_pinned_plan_with_other_bytes_is_not_run_and_writes_nothing(project: Path) -> None:
    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    pinned = project / spec.flows["set-340-generation"].plan
    pinned.write_bytes(pinned.read_bytes() + b" ")
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["set-340-generation"]
    )
    row = report["flows"][0]
    assert row["status"] == "not_run" and row["reason"] == "plan_digest_mismatch"
    assert not (project / spec.documents["set-340-generation-config"].output).exists()


def test_an_unfrozen_set_plan_is_not_run_while_its_file_is_absent(project: Path) -> None:
    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    absent = project / spec.flows["set-extra-edit"].plan
    absent.unlink()
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["set-extra-edit"]
    )
    row = report["flows"][0]
    assert row["status"] == "not_run" and row["missing_plan"] == spec.flows["set-extra-edit"].plan


def test_the_340_variants_keep_the_registered_cases_and_change_only_the_run_settings(
    project: Path,
) -> None:
    """Decision 486 run settings: n 1 and cooldown 10 s; the registered plan is not edited."""

    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    registered = {
        flow_id: (project / spec.flows[flow_id].plan).read_bytes()
        for flow_id in ("set-340-generation", "set-340-edit")
    }
    report = vfp.render_all(
        project,
        spec,
        base_config=BASE_CONFIG,
        run_dir=RUN_DIR,
        flows=["set-340-generation", "set-340-edit"],
    )
    for row in report["flows"]:
        flow = spec.flows[row["flow"]]
        variant = flow.plan_variant
        assert variant and row["status"] == "rendered" and row["plan"] == variant.output
        assert row["registered_plan"] == flow.plan
        assert row["variant"]["label"] == "decision 486 run settings"
        assert (project / flow.plan).read_bytes() == registered[row["flow"]]
        before = json.loads(registered[row["flow"]])
        after = json.loads((project / variant.output).read_text("utf-8"))
        assert after["inter_job_cooldown_seconds"] == 10 != before["inter_job_cooldown_seconds"]
        assert after["output_root"] == variant.output_root != before["output_root"]
        assert "decision 486 run settings" in after["registered_set"]
        assert vfp.cases_digest(before["cases"]) == variant.cases_sha256
        if variant.case_n is None:
            assert after["cases"] == before["cases"]
        else:
            assert {case["n"] for case in after["cases"]} == {1}
            assert [{**c, "n": 0} for c in after["cases"]] == [
                {**c, "n": 0} for c in before["cases"]
            ]
        preflight = yaml.safe_load((project / row["documents"]["preflight"]).read_text("utf-8"))
        assert preflight["outputs"] == [f"{variant.output_root}/{flow.run_id}"]


def test_the_committed_variants_pin_the_cases_of_the_registered_340_plans() -> None:
    spec = _spec()
    for flow_id, count in (("set-340-generation", 13), ("set-340-edit", 14)):
        variant = spec.flows[flow_id].plan_variant
        assert variant is not None and variant.label == "decision 486 run settings"
        assert variant.inter_job_cooldown_seconds == 10
        assert variant.output.endswith(".local.json") and variant.output_root.startswith("runs/")
        registered = ROOT / spec.flows[flow_id].plan
        if registered.is_file():  # the registered plans live in the gitignored runs/ tree
            cases = json.loads(registered.read_text("utf-8"))["cases"]
            assert len(cases) == count and vfp.cases_digest(cases) == variant.cases_sha256
    assert spec.flows["set-340-generation"].plan_variant.case_n == 1  # type: ignore[union-attr]
    assert spec.flows["set-340-edit"].plan_variant.case_n is None  # type: ignore[union-attr]


def test_a_registered_plan_with_other_cases_is_not_run_and_writes_no_variant(
    project: Path,
) -> None:
    spec = _spec_with_set_plans(project)
    flow = spec.flows["set-340-generation"]
    assert flow.plan_variant is not None
    _reports(project, spec)
    changed = copy.deepcopy(RAW_SPEC)
    for flow_id in STAND_IN_FLOWS:
        body = changed["flows"][flow_id]
        target = project / body["plan"]
        if body["plan_sha256"] is not None:
            body["plan_sha256"] = hashlib.sha256(target.read_bytes()).hexdigest()
    # The pin matches the file bytes, but the pinned case list is another one.
    changed["flows"]["set-340-generation"]["plan_variant"]["cases_sha256"] = "a" * 64
    other = vfp.parse_spec(changed)
    report = vfp.render_all(
        project, other, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["set-340-generation"]
    )
    row = report["flows"][0]
    assert row["status"] == "not_run" and row["reason"] == "plan_cases_digest_mismatch"
    assert not (project / flow.plan_variant.output).exists()


def test_a_variant_of_an_unpinned_plan_or_a_non_generated_output_is_refused() -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["edit"]["plan_variant"] = copy.deepcopy(
        raw["flows"]["set-340-edit"]["plan_variant"]
    )
    with pytest.raises(FlowProfileError, match="pinned"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["set-340-edit"]["plan_variant"]["output"] = "configs/evaluation/plan.json"
    with pytest.raises(FlowProfileError, match=r"\.local\.json"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    del raw["flows"]["set-340-edit"]["plan_variant"]["inter_job_cooldown_seconds"]
    with pytest.raises(FlowProfileError, match="keys differ"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["set-340-edit"]["plan_variant"]["inter_job_cooldown_seconds"] = -1
    with pytest.raises(FlowProfileError, match="non-negative"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["set-340-edit"]["output_path"] = "runs/x/report.json"
    with pytest.raises(FlowProfileError, match="both"):
        vfp.parse_spec(raw)


def test_the_count_flow_renders_with_its_report_file_as_the_preflight_output(
    project: Path,
) -> None:
    spec = _spec_with_set_plans(project)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["set-count-verify"]
    )
    assert report["stages_verified"] and not report["services"]
    row = report["flows"][0]
    flow = spec.flows["set-count-verify"]
    assert row["status"] == "rendered" and flow.output_path
    preflight = yaml.safe_load((project / row["documents"]["preflight"]).read_text("utf-8"))
    assert preflight["outputs"] == [f"{RUN_DIR}/vast-count-verify-vlm.json"]
    assert preflight["runtime_profiles"] == [row["documents"]["config"]]
    assert preflight["artifact_groups"] == ["vlm_qwen_gguf"]
    config = yaml.safe_load((project / row["documents"]["config"]).read_text("utf-8"))
    assert config["count_verification"]["route"] == "vlm"


def test_the_unmeasured_values_are_listed_with_their_figure_and_must_resolve() -> None:
    spec = _spec()
    rows = {row["path"]: row for row in vfp.unmeasured_report(spec)}
    lease = rows["vlm_members.l40s.lease_timeout_seconds"]
    assert lease["value"] == spec.vlm_members["l40s"].lease_timeout_seconds
    assert lease["status"] == "unmeasured, measured on the rental"
    assert ("documents", "dino-service", "set", "dino.resources.gpu_vram_budget_bytes") in {
        row.path for row in spec.unmeasured_values
    }
    for member in ("l40s", "h200"):
        for key in (
            "lease_timeout_seconds",
            "gateway_request_timeout_seconds",
            "drain_deadline_seconds",
            "ram_budget_bytes",
        ):
            assert f"vlm_members.{member}.{key}" in rows
    for path in (["vlm_members", "l40s", "nope"], ["vlm_members", "l40s"], ["flows"]):
        raw = copy.deepcopy(RAW_SPEC)
        raw["unmeasured_values"].append({"path": path, "measured_by": "x"})
        with pytest.raises(FlowProfileError, match="path"):
            vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["unmeasured_values"].append(copy.deepcopy(raw["unmeasured_values"][0]))
    with pytest.raises(FlowProfileError, match="repeats"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    del raw["unmeasured_values"]
    with pytest.raises(FlowProfileError, match="unmeasured_values"):
        vfp.parse_spec(raw)


def test_the_render_report_lists_the_unmeasured_values(project: Path) -> None:
    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["generation"]
    )
    assert report["unmeasured_values"] == vfp.unmeasured_report(spec)


@pytest.mark.parametrize("digest", ["", "A" * 64, "a" * 63, "g" * 64, 5])
def test_a_malformed_plan_pin_is_refused(digest: object) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["flows"]["set-340-edit"]["plan_sha256"] = digest
    with pytest.raises(FlowProfileError, match="plan_sha256"):
        vfp.parse_spec(raw)


def test_a_flow_without_the_pin_key_is_refused() -> None:
    raw = copy.deepcopy(RAW_SPEC)
    del raw["flows"]["generation"]["plan_sha256"]
    with pytest.raises(FlowProfileError, match="plan_sha256"):
        vfp.parse_spec(raw)


def test_the_committed_reference_files_match_their_pins() -> None:
    spec = _spec()
    rows = vfp.check_references(ROOT, spec)
    assert {row["path"] for row in rows} == {"evaluation-data/r3-a0/kb-keyword-map-v1.json"}
    assert {row["status"] for row in rows} == {"ok"}
    # The keyword map gold-labels the 70 cases of the 340 sets (II 13, III 14, IV 26, V 17).
    keyword_map = json.loads(
        (ROOT / "evaluation-data/r3-a0/kb-keyword-map-v1.json").read_text("utf-8")
    )
    assert len(keyword_map["cases"]) == 70


def test_a_changed_or_absent_reference_file_is_listed_not_hidden(tmp_path: Path) -> None:
    spec = _spec()
    root = tmp_path / "root"
    target = root / spec.reference_files[0].path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"other bytes")
    statuses = {row["path"]: row["status"] for row in vfp.check_references(root, spec)}
    assert statuses[spec.reference_files[0].path] == "mismatch"
    target.unlink()
    statuses = {row["path"]: row["status"] for row in vfp.check_references(root, spec)}
    assert statuses[spec.reference_files[0].path] == "missing"


def test_a_malformed_reference_file_row_is_refused() -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["reference_files"][0]["sha256"] = "x"
    with pytest.raises(FlowProfileError, match="sha256"):
        vfp.parse_spec(raw)
    raw = copy.deepcopy(RAW_SPEC)
    raw["reference_files"].append(dict(raw["reference_files"][0]))
    with pytest.raises(FlowProfileError, match="repeats"):
        vfp.parse_spec(raw)


def test_the_feature_batch_rows_carry_the_confirmed_e1_e2_e3_mapping() -> None:
    rows = _spec().stages
    assert not any(row.state.startswith("pending feature batch") for row in rows)
    assert not any("not built" in (row.reason or "") for row in rows)
    on_stages = {row.stage: row for row in rows if row.state == "on"}
    off_stages = {row.stage: row for row in rows if row.state == "off"}
    assert any("reference long side" in stage for stage in on_stages)
    assert any("request images" in stage for stage in off_stages)
    assert any("text_check" in stage and "OCR readers" in stage for stage in off_stages)
    assert any("HTML report" in stage and "342 likeness" in stage for stage in off_stages)
    for row in off_stages.values():
        assert row.reason and "Implemented in src/image_correction/" in row.reason
        assert not row.checks


def test_an_unknown_stage_state_is_refused() -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["stages"][-1]["state"] = "pending feature batch (E4)"
    with pytest.raises(FlowProfileError, match="state"):
        vfp.parse_spec(raw)


# ---------------------------------------------------------------------------------------
# Transfer
# ---------------------------------------------------------------------------------------


@pytest.fixture
def transfer_root(tmp_path: Path) -> Path:
    root = tmp_path / "source"
    for entry in _spec().transfer:
        if entry.kind == "file":
            (root / entry.path).parent.mkdir(parents=True, exist_ok=True)
            (root / entry.path).write_text("file " + entry.path, encoding="utf-8")
        elif entry.required:
            (root / entry.path / "sub").mkdir(parents=True, exist_ok=True)
            (root / entry.path / "a.txt").write_text("a " + entry.path, encoding="utf-8")
            (root / entry.path / "sub" / "b.bin").write_bytes(b"\x00\x01" + entry.path.encode())
    return root


def test_transfer_round_trip_places_every_listed_file(transfer_root: Path, tmp_path: Path) -> None:
    spec = _spec()
    document = vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    assert document["schema"] == "vast-transfer/1" and document["files"]
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    placed = vfp.place_transfer(target, spec, "runs/vast-transfer")
    assert placed["placed"] == len(document["files"])
    for row in document["files"]:
        assert hashlib.sha256((target / row["path"]).read_bytes()).hexdigest() == row["sha256"]


@pytest.mark.parametrize(
    "path", ["runs/vast/evidence", "runs/vast-transfer/x", "runs/vast", "other/plans", "runs"]
)
def test_a_transfer_entry_never_targets_the_rentals_own_run_directories(path: str) -> None:
    raw = copy.deepcopy(RAW_SPEC)
    raw["transfer"].append({"path": path, "kind": "dir", "required": False, "why": "probe"})
    with pytest.raises(FlowProfileError):
        vfp.parse_spec(raw)


def test_a_registered_plan_directory_travels_with_the_transfer(
    transfer_root: Path, tmp_path: Path
) -> None:
    spec = _spec()
    document = vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    plans = [row["path"] for row in document["files"] if row["path"].startswith("runs/r3-gpu4/")]
    assert plans
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs/vast-transfer", target / "runs/vast-transfer")
    vfp.place_transfer(target, spec, "runs/vast-transfer")
    assert all((target / path).is_file() for path in plans)


def test_an_optional_transfer_path_is_skipped_only_when_absent(transfer_root: Path) -> None:
    spec = _spec()
    optional = [entry.path for entry in spec.transfer if not entry.required]
    assert optional
    document = vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    assert document["skipped_optional"] == optional


def test_a_missing_required_transfer_path_is_refused(transfer_root: Path) -> None:
    spec = _spec()
    required = next(entry.path for entry in spec.transfer if entry.required)
    shutil.rmtree(transfer_root / required)
    with pytest.raises(FlowProfileError, match="missing"):
        vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")


def _rewrite_archive(directory: Path, edit: Any) -> None:
    archive_path = directory / "transfer.tar"
    with tarfile.open(archive_path, "r") as source:
        members = []
        for member in source.getmembers():
            handle = source.extractfile(member) if member.isreg() else None
            members.append((member, handle.read() if handle else b""))
    members = edit(members)
    with tarfile.open(archive_path, "w") as out:
        for info, data in members:
            import io

            out.addfile(info, io.BytesIO(data))
    manifest_path = directory / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["archive_sha256"] = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def test_a_tampered_archive_is_refused_before_anything_is_written(
    transfer_root: Path, tmp_path: Path
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    archive = transfer_root / "runs/vast-transfer/transfer.tar"
    data = bytearray(archive.read_bytes())
    data[600] ^= 0xFF
    archive.write_bytes(bytes(data))
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError, match="does not match"):
        vfp.place_transfer(target, spec, "runs/vast-transfer")
    assert not (target / "data").exists()


def test_a_member_with_changed_content_is_refused_even_with_a_matching_archive_hash(
    transfer_root: Path, tmp_path: Path
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    directory = transfer_root / "runs/vast-transfer"

    def edit(members: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        info, data = members[0]
        info.size = len(data) + 1
        return [(info, data + b"x"), *members[1:]]

    _rewrite_archive(directory, edit)
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError, match="does not match its manifest"):
        vfp.place_transfer(target, spec, "runs/vast-transfer")


def test_a_same_size_member_with_other_bytes_is_refused_by_its_hash(
    transfer_root: Path, tmp_path: Path
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    directory = transfer_root / "runs/vast-transfer"

    def edit(members: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        info, data = members[0]
        assert data
        return [(info, bytes([data[0] ^ 0x01]) + data[1:]), *members[1:]]

    _rewrite_archive(directory, edit)
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError, match="does not match its manifest"):
        vfp.place_transfer(target, spec, "runs/vast-transfer")


@pytest.mark.parametrize(
    "name",
    ["../escape.txt", "/abs.txt", "data/../../escape.txt", "other/file.txt", "data/unlisted/x.txt"],
)
def test_a_member_outside_the_listed_data_paths_is_refused(
    transfer_root: Path, tmp_path: Path, name: str
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    directory = transfer_root / "runs/vast-transfer"

    def edit(members: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        info, data = members[0]
        info.name = name
        return [(info, data), *members[1:]]

    _rewrite_archive(directory, edit)
    manifest_path = directory / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["files"][0]["path"] = name
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError):
        vfp.place_transfer(target, spec, "runs/vast-transfer")
    assert not (tmp_path / "escape.txt").exists()


def test_a_link_member_is_refused(transfer_root: Path, tmp_path: Path) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    directory = transfer_root / "runs/vast-transfer"

    def edit(members: list[tuple[tarfile.TarInfo, bytes]]) -> list[tuple[tarfile.TarInfo, bytes]]:
        info, _ = members[0]
        link = tarfile.TarInfo(info.name)
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc/passwd"
        return [(link, b""), *members[1:]]

    _rewrite_archive(directory, edit)
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError):
        vfp.place_transfer(target, spec, "runs/vast-transfer")


def test_a_malformed_manifest_is_refused_with_a_message_not_a_traceback(
    transfer_root: Path, tmp_path: Path
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    manifest_path = transfer_root / "runs/vast-transfer/MANIFEST.json"
    manifest = json.loads(manifest_path.read_text("utf-8"))
    manifest["files"] = [{"path": "data/x"}]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError, match="malformed"):
        vfp.place_transfer(target, spec, "runs/vast-transfer")


TOO_DEEP = "[" * 65 + "]" * 65


@pytest.mark.parametrize(
    "body",
    [TOO_DEEP, " " * (vfp.MAX_JSON_FILE_BYTES + 1)],
    ids=["too-deep", "over-the-byte-cap"],
)
def test_a_too_deep_or_oversize_manifest_is_refused(
    transfer_root: Path, tmp_path: Path, body: str
) -> None:
    spec = _spec()
    vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")
    (transfer_root / "runs/vast-transfer/MANIFEST.json").write_text(body, encoding="utf-8")
    target = tmp_path / "target"
    shutil.copytree(transfer_root / "runs", target / "runs")
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.place_transfer(target, spec, "runs/vast-transfer")


@pytest.mark.parametrize(
    "body",
    [TOO_DEEP, " " * (vfp.MAX_JSON_FILE_BYTES + 1)],
    ids=["too-deep", "over-the-byte-cap"],
)
def test_a_too_deep_or_oversize_plan_is_refused_by_every_plan_reader(
    project: Path, body: str
) -> None:
    spec = _spec()
    arm = spec.arms["add-boxes"]
    plan = project / spec.flows[arm.flow].plan
    plan.write_text(body, encoding="utf-8")
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.arm_case_ids(project, spec, arm)
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.derive_arm_plan(project, spec, arm)
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp._plan_output_root(project, spec.flows[arm.flow].plan)
    variant = vfp.PlanVariant(
        output="runs/variant.json",
        output_root="runs/variant",
        cases_sha256="0" * 64,
        case_n=None,
        inter_job_cooldown_seconds=1.0,
        label="variant",
    )
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.derive_plan_variant(plan, variant)


def test_a_too_deep_spec_file_is_refused(tmp_path: Path) -> None:
    (tmp_path / "configs/vast").mkdir(parents=True)
    (tmp_path / "configs/vast/flow-profiles.json").write_text(TOO_DEEP, encoding="utf-8")
    with pytest.raises(FlowProfileError, match="not UTF-8 JSON"):
        vfp.load_spec(tmp_path)


def test_a_symlink_in_a_transfer_directory_is_refused(transfer_root: Path) -> None:
    spec = _spec()
    required = next(
        entry.path for entry in spec.transfer if entry.required and entry.kind != "file"
    )
    try:
        os.symlink(transfer_root / required / "a.txt", transfer_root / required / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are not available")
    with pytest.raises(FlowProfileError, match="link"):
        vfp.build_transfer(transfer_root, spec, "runs/vast-transfer")


# ---------------------------------------------------------------------------------------
# VLM members and the warm pool
# ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("member", sorted(RAW_SPEC["vlm_members"]))
def test_the_committed_vlm_member_equals_its_render(member: str) -> None:
    spec = _spec()
    rendered = vfp.render_vlm_member(ROOT, spec, member)
    assert (ROOT / spec.vlm_members[member].output).read_text("utf-8") == rendered


@pytest.mark.parametrize(
    ("pool", "host", "vlm"),
    [
        (
            "concept-models.l40s.example.yaml",
            "configs/hosts/l40s.example.yaml",
            "configs/services/vlm-l40s.example.yaml",
        ),
        (
            "concept-models.h200.example.yaml",
            "configs/hosts/h200.example.yaml",
            "configs/services/vlm-h200.example.yaml",
        ),
    ],
)
def test_pool_host_file_and_vlm_member_load_with_their_own_loaders(
    pool: str, host: str, vlm: str
) -> None:
    from image_correction.concept_model_pool import load_concept_model_pool
    from image_correction.config import load_service_settings
    from image_correction.host_service_set import load_host_service_set

    load_concept_model_pool(ROOT, Path("configs/services") / pool)
    load_host_service_set(ROOT, host)
    load_service_settings(vlm, ROOT, "vlm")


def test_the_l40s_pool_holds_the_decision_399_budget() -> None:
    block = yaml.safe_load(
        (ROOT / "configs/services/concept-models.l40s.example.yaml").read_text("utf-8")
    )
    pool = block["concept_model_pool"]
    warm = pool["warm_pool"]
    assert warm["approval_decision"] == "399"
    assert warm["ram_budget_bytes"] == 24 * 1024**3
    assert warm["vram_budget_bytes"] == 12 * 1024**3
    assert warm["cpu_threads_budget"] == 6
    assert pool["idle_grace_seconds"] == 900.0
    assert pool["gpu_sharing"]["mode"] == "host_lease"
    assert pool["gpu_sharing"]["host_service_set"] == "configs/hosts/l40s.example.yaml"


def test_an_l40s_pool_with_a_smaller_ram_budget_than_its_members_is_refused(tmp_path: Path) -> None:
    from image_correction.concept_model_pool import load_concept_model_pool

    root = tmp_path / "p"
    copy_tracked_tree(ROOT, root)
    path = root / "configs/services/concept-models.l40s.example.yaml"
    document = yaml.safe_load(path.read_text("utf-8"))
    document["concept_model_pool"]["warm_pool"]["ram_budget_bytes"] = 1024**3
    path.write_text(yaml.safe_dump(document), encoding="utf-8")
    with pytest.raises(Exception):  # noqa: B017 - the loader's own refusal type
        load_concept_model_pool(root, Path("configs/services/concept-models.l40s.example.yaml"))


# ---------------------------------------------------------------------------------------
# The kit: host profile steps, bootstrap script and run_flow.sh
# ---------------------------------------------------------------------------------------


def _steps() -> dict[str, dict[str, Any]]:
    return {step["id"]: step for step in json.loads(HOST_JSON.read_text("utf-8"))["steps"]}


def test_every_arm_and_set_flow_has_a_kit_step_that_runs_it_through_run_flow() -> None:
    spec = _spec()
    steps = _steps()
    for arm in spec.arms.values():
        if arm.reuse_flow_run is not None:
            # Decision 495: the baseline is the main run's first cases, so no step runs it.
            assert f"arm-{arm.arm_id}" not in steps
            continue
        if arm.arm_id in DEFERRED_ARMS:
            assert f"arm-{arm.arm_id}" not in steps
            continue
        step = steps[f"arm-{arm.arm_id}"]
        command = step["command"]
        assert command[:2] == ["bash", "scripts/vast/run_flow.sh"]
        assert command[command.index("--flow") + 1] == arm.flow
        assert command[command.index("--arm") + 1] == arm.arm_id
        assert f"configs/evaluation/vast-arm-{arm.arm_id}.local.yaml" in command
        assert f"configs/preflight/vast-arm-{arm.arm_id}.local.yaml" in command
        assert f"{spec.arm_plan_directory}/{arm.arm_id}.json" in command
        assert command[command.index("--run-id") + 1] == f"vast-arm-{arm.arm_id}"
        # A 10-case arm plan is a subset of the 30 approved sources (decision 505).
        assert "--approved-subset" in command
    assert {a.arm_id for a in spec.arms.values() if a.reuse_flow_run is None} - {
        s.removeprefix("arm-") for s in steps if s.startswith("arm-")
    } == set(DEFERRED_ARMS)
    for group in {arm.group for arm in spec.arms.values()}:
        if group in DEFERRED_GROUPS:
            assert f"compare-{group}" not in steps
            continue
        step = steps[f"compare-{group}"]
        assert step["depends_on"][0] == "comparison-specs"
        arms = [a for a in spec.arms.values() if a.group == group]
        needed = {f"arm-{a.arm_id}" for a in arms if a.reuse_flow_run is None}
        needed |= {f"flow-{a.reuse_flow_run}" for a in arms if a.reuse_flow_run is not None}
        assert needed <= set(step["depends_on"])
    for flow_id in SET_FLOWS:
        flow = spec.flows[flow_id]
        if flow_id in DEFERRED_SET_FLOWS:
            assert flow_id not in steps
            continue
        command = steps[flow_id]["command"]
        assert command[command.index("--flow") + 1] == flow_id
        assert spec.documents[flow.config_doc].output in command
        assert spec.documents[flow.preflight_doc].output in command
        if flow_id == "set-count-verify":
            continue
        assert command[command.index("--run-id") + 1] == flow.run_id
        if flow.plan_variant is not None:
            # The kit runs the derived plan; the registered plan is only pinned and transferred.
            assert "{plan_" + flow_id.replace("-", "_") + "}" in command


def test_the_count_step_verifies_the_existing_images_and_regenerates_nothing() -> None:
    spec = _spec()
    steps = _steps()
    assert "set-count-images" not in steps
    step = steps["set-count-verify"]
    flow = spec.flows["set-count-verify"]
    command = step["command"]
    joined = " ".join(command)
    assert "generate_count_sets" not in joined
    assert "count_verifier_qualification.py" in joined
    assert command[command.index("--route") + 1] == "vlm"
    assert command[command.index("--output") + 1] == flow.output_path
    assert flow.plan_sha256 and flow.plan.startswith("runs/count-verifier/count-verifier-r3/")
    assert {"{count_set}", "{count_verify_concurrency}"} <= set(command)
    transfer = {entry.path for entry in spec.transfer}
    assert flow.plan in transfer
    assert "runs/count-verifier/count-verifier-r3/images" in transfer


def test_main_flow_steps_run_through_run_flow_and_wait_for_the_rendered_profiles() -> None:
    steps = _steps()
    spec = _spec()
    for flow_id, render_id in (
        ("generation", "flow-profiles"),
        ("edit", "flow-profiles-edit"),
        ("generate-edit", "flow-profiles-generate-edit"),
        ("followups", "flow-profiles-followups"),
    ):
        step = steps[f"flow-{flow_id}"]
        assert step["command"][:2] == ["bash", "scripts/vast/run_flow.sh"]
        assert step["command"][step["command"].index("--flow") + 1] == flow_id
        assert render_id in step["depends_on"]
        assert spec.flows[flow_id].run_id in step["command"]
    # Decision 505: the Qwen-Image and SDXL flows run as 10-case arms, not as 30-job flows.
    for flow_id in DEFERRED_FLOWS:
        assert flow_id in spec.flows and f"flow-{flow_id}" not in steps


def test_the_same_rental_reports_are_produced_before_the_profiles_are_rendered() -> None:
    steps = _steps()
    order = list(steps)
    spec = _spec()
    produced = {
        "flux-base": "plan-flux-live",
        "flux-service": "plan-flux-service",
        "flux-images-edit": "requal-flux-images-edit",
        "qwen-base": "plan-qwen-live",
        "qwen-service": "plan-qwen-service",
        "qwen-http": "plan-qwen-http",
        "qwen-images-edit": "requal-qwen-images-edit",
        "sdxl-base": "plan-sdxl-live",
        "sdxl-service": "plan-sdxl-service",
        "sdxl-images-edit": "requal-sdxl-images-edit",
    }
    for step_id, step in steps.items():
        if not step_id.startswith("flow-profiles"):
            continue
        command = step["command"]
        flow = spec.flows[command[command.index("--flow") + 1]]
        for backend in flow.evidence:
            for row in spec.evidence[backend]:
                if row.report:
                    producer = produced[row.report.split("/")[0]]
                    assert order.index(producer) < order.index(step_id)
    assert order.index("flow-profiles") < order.index("flow-generation")
    assert order.index("place-transfer") < order.index("plan-doctor")


def test_the_kit_resolves_every_placeholder_of_the_new_steps() -> None:
    from image_correction.vast_host import format_command, load_host_profile

    profile = load_host_profile(HOST_JSON)
    context = {
        "python": "py",
        "root": "r",
        "config": "c",
        "host_profile": "h",
        "run_dir": RUN_DIR,
        "embedding_config": "e",
        **profile.inputs,
        **profile.prompts,
    }
    for step_id, step in _steps().items():
        if step_id.startswith(("arm-", "compare-", "set-", "flow-", "place-", "comparison-")):
            rendered = format_command(step["command"], context)
            assert not any(re.search(r"\{[a-z_]+\}", token) for token in rendered), step_id
            for required in step["requires_files"]:
                assert "{" not in format_command([required], context)[0]


def test_bootstrap_script_has_a_function_for_each_new_artifact_step() -> None:
    text = (ROOT / "scripts/vast/bootstrap.sh").read_text("utf-8")
    for name in ("artifacts_pool", "artifacts_dino"):
        assert f"step_{name}()" in text
    assert "acquire_profile_manifest restorer_manifest" in text
    assert "acquire_profile_manifest reranker_manifest" in text
    assert "acquire_profile_manifest concept_embedder_manifest" in text
    assert "acquire_profile_manifest dino_manifest" in text


@pytest.mark.parametrize("name", ["l40s-host.json", "rtx5090-host.json"])
def test_the_new_artifact_keys_name_existing_manifests(name: str) -> None:
    artifacts = json.loads((ROOT / "configs/vast" / name).read_text("utf-8"))["artifacts"]
    for key in (
        "restorer_manifest",
        "reranker_manifest",
        "concept_embedder_manifest",
        "dino_manifest",
    ):
        assert (ROOT / artifacts[key]).is_file(), key


def test_a_host_profile_without_the_new_artifact_keys_is_refused(tmp_path: Path) -> None:
    from image_correction.vast_host import VastHostError, load_host_profile

    document = json.loads(HOST_JSON.read_text("utf-8"))
    del document["artifacts"]["dino_manifest"]
    target = tmp_path / "host.json"
    target.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(VastHostError):
        load_host_profile(target)


def _find_bash() -> str | None:
    if sys.platform == "win32":
        git_bash = Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Git/bin/bash.exe"
        candidates = [str(git_bash)] if git_bash.is_file() else []
    else:
        found = shutil.which("bash")
        candidates = [found] if found else []
    for candidate in candidates:
        try:
            done = subprocess.run(
                [candidate, "-c", "exit 0"], capture_output=True, timeout=60, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return candidate
    return None


BASH = _find_bash()
needs_bash = pytest.mark.skipif(BASH is None, reason="no usable bash on this machine")


@pytest.fixture
def mini(tmp_path: Path) -> Path:
    root = tmp_path / "mini"
    shutil.copytree(ROOT / "scripts/vast", root / "scripts/vast")
    copy_tracked_tree(ROOT, root, "configs/vast")
    package = root / "src/image_correction"
    package.mkdir(parents=True)
    # ``profile_overlay`` is the standard-library leaf that ``vast_flow_profile`` imports at load.
    for name in ("__init__.py", "vast_host.py", "vast_flow_profile.py", "profile_overlay.py"):
        shutil.copy2(ROOT / "src/image_correction" / name, package / name)
    shim = root / "shim"
    shim.mkdir()
    launcher = shim / "python3"
    launcher.write_bytes(
        b'#!/bin/sh\nexec "' + Path(sys.executable).as_posix().encode() + b'" "$@"\n'
    )
    launcher.chmod(launcher.stat().st_mode | stat.S_IXUSR)
    return root


def _run_flow(mini: Path, *args: str) -> subprocess.CompletedProcess[str]:
    assert BASH is not None
    env = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    env["PATH"] = str(mini / "shim") + os.pathsep + env.get("PATH", "")
    env["PYTHONNOUSERSITE"] = "1"
    return subprocess.run(
        [BASH, "scripts/vast/run_flow.sh", *args],
        cwd=mini,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


@needs_bash
def test_run_flow_lists_the_listeners_of_a_flow_and_of_an_arm(mini: Path) -> None:
    done = _run_flow(mini, "--flow", "generate-edit", "--list")
    assert done.returncode == 0, done.stderr
    rows = [line.split("\t") for line in done.stdout.splitlines()]
    assert [row[0] for row in rows] == ["embedding", "knowledge", "dino", "flux", "correction"]
    assert rows[4][1:4] == ["8070", "/health/live", "correction-serve"]
    arm = _run_flow(mini, "--flow", "edit", "--arm", "placement-replan", "--list")
    assert [line.split("\t")[0] for line in arm.stdout.splitlines()] == [
        "embedding",
        "knowledge",
        "flux",
        "qwen",
    ]


@needs_bash
def test_run_flow_runs_a_flow_without_listeners_around_its_driver_only(mini: Path) -> None:
    listed = _run_flow(mini, "--flow", "set-count-verify", "--list")
    assert listed.returncode == 0, listed.stderr
    assert listed.stdout.strip() == ""
    done = _run_flow(mini, "--flow", "set-count-verify", "--dry-run", "--", "echo", "driver-ran")
    assert done.returncode == 0, done.stderr
    assert "start " not in done.stdout and "+ echo driver-ran" in done.stdout
    assert done.stdout.count("gpu-free") == 2


@needs_bash
@pytest.mark.parametrize(
    "args",
    [["--flow", "ghost", "--list"], ["--flow", "edit", "--arm", "ghost", "--list"], ["--bogus"]],
)
def test_run_flow_refuses_unknown_flows_arms_and_arguments(mini: Path, args: list[str]) -> None:
    done = _run_flow(mini, *args)
    assert done.returncode != 0


@needs_bash
def test_run_flow_refuses_a_reused_baseline_arm(mini: Path) -> None:
    for args in (["--list"], ["--dry-run", "--run-dir", RUN_DIR, "--", "echo", "hi"]):
        done = _run_flow(mini, "--flow", "edit", "--arm", "add-boxes", *args)
        assert done.returncode != 0 and "echo" not in done.stdout


@needs_bash
def test_run_flow_needs_a_driver_command_and_an_arm_needs_a_run_dir(mini: Path) -> None:
    assert _run_flow(mini, "--flow", "edit").returncode != 0
    done = _run_flow(
        mini, "--flow", "edit", "--arm", "add-editor-placed", "--dry-run", "--", "echo", "hi"
    )
    assert done.returncode != 0 and "--run-dir" in (done.stdout + done.stderr)


@needs_bash
def test_run_flow_dry_run_starts_each_listener_then_the_driver_and_checks_the_gpu(
    mini: Path,
) -> None:
    done = _run_flow(mini, "--flow", "generation", "--dry-run", "--", "echo", "driver-ran")
    assert done.returncode == 0, done.stderr
    out = done.stdout
    starts = [
        m.start()
        for m in re.finditer(r"start (embedding|knowledge|dino|flux) on 127\.0\.0\.1", out)
    ]
    assert len(starts) == 4 and starts == sorted(starts)
    assert out.index("run the driver for flow generation") > starts[-1]
    assert out.count("gpu-free") == 2
    assert "+ echo driver-ran" in out
    assert "editor-serve" in out and "--service-id flux2-klein-editor" in out
    assert "dino_server" in out


@needs_bash
def test_run_flow_script_traps_exit_and_signals_and_stops_in_reverse_order() -> None:
    text = (ROOT / "scripts/vast/run_flow.sh").read_text("utf-8")
    assert "trap flow_cleanup EXIT" in text and "INT" in text and "TERM" in text
    assert "index = ${#PIDS[@]} - 1; index >= 0" in text
    assert "\r" not in text


# ---------------------------------------------------------------------------------------
# --fold-check (T-FOLD-ADOPT; decisions 569, 570): off unless asked for, on after the gate
# ---------------------------------------------------------------------------------------


def _with_fold_overlay(project: Path, text: str | None = None) -> None:
    """The overlay is a new file: copy it into the throw-away tree (tracked copies skip it)."""

    target = project / vfp.FOLD_CHECK_OVERLAY
    target.parent.mkdir(parents=True, exist_ok=True)
    source = ROOT / vfp.FOLD_CHECK_OVERLAY
    target.write_text(text or source.read_text("utf-8"), encoding="utf-8", newline="\n")


def _fold_block(project: Path, relative: str) -> dict[str, Any]:
    raw = yaml.safe_load((project / relative).read_text("utf-8"))
    block: dict[str, Any] = raw["requirement_planner"]["edit_fold_check"]
    return block


def test_a_plain_render_keeps_the_fold_check_off_in_every_flow(project: Path) -> None:
    _with_fold_overlay(project)
    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    report = vfp.render_all(
        project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=LOADABLE_FLOWS
    )
    assert [row["status"] for row in report["flows"]] == ["rendered"] * len(LOADABLE_FLOWS)
    for row in report["flows"]:
        assert "fold_check" not in row
        assert _fold_block(project, row["documents"]["config"]) == {
            "mode": "off",
            "timeout_seconds": 60.0,
        }


def test_the_fold_check_flag_switches_every_flow_runtime_profile_to_cross_check(
    project: Path,
) -> None:
    _with_fold_overlay(project)
    spec = _spec_with_set_plans(project)
    _reports(project, spec)
    report = vfp.render_all(
        project,
        spec,
        base_config=BASE_CONFIG,
        run_dir=RUN_DIR,
        fold_check=True,
        flows=LOADABLE_FLOWS,
    )
    assert [row["status"] for row in report["flows"]] == ["rendered"] * len(LOADABLE_FLOWS)
    for row in report["flows"]:
        assert row["fold_check"] == "cross_check"
        assert _fold_block(project, row["documents"]["config"]) == {
            "mode": "cross_check",
            "timeout_seconds": 60.0,
        }
    # Only the planner's second key moves: the preflight document is untouched.
    preflight = yaml.safe_load(
        (project / spec.documents["generation-preflight"].output).read_text("utf-8")
    )
    assert "requirement_planner" not in preflight


def test_the_fold_check_flag_reaches_an_arm_profile_and_defaults_to_off(project: Path) -> None:
    _with_fold_overlay(project)
    spec = _spec()
    _reports(project, spec)
    arm = "add-editor-placed"
    plain = vfp.render_arm(project, spec, arm, base_config=BASE_CONFIG, run_dir=RUN_DIR)
    assert _fold_block(project, plain["documents"]["config"])["mode"] == "off"
    flagged = vfp.render_arm(
        project, spec, arm, base_config=BASE_CONFIG, run_dir=RUN_DIR, fold_check=True
    )
    assert flagged["fold_check"] == "cross_check"
    assert _fold_block(project, flagged["documents"]["config"])["mode"] == "cross_check"


def test_a_fold_check_timeout_not_below_the_planner_deadline_fails_the_render(
    project: Path,
) -> None:
    text = (ROOT / vfp.FOLD_CHECK_OVERLAY).read_text("utf-8")
    assert "timeout_seconds: 60.0" in text
    _with_fold_overlay(project, text.replace("timeout_seconds: 60.0", "timeout_seconds: 99999.0"))
    spec = _spec()
    _reports(project, spec)
    with pytest.raises(FlowProfileError, match="refused by its loader"):
        vfp.render_all(
            project,
            spec,
            base_config=BASE_CONFIG,
            run_dir=RUN_DIR,
            flows=["edit"],
            fold_check=True,
        )
    assert not (project / spec.documents["edit-config"].output).exists()


def test_a_missing_overlay_file_fails_the_flagged_render_not_the_plain_one(project: Path) -> None:
    spec = _spec()
    _reports(project, spec)
    (project / vfp.FOLD_CHECK_OVERLAY).unlink(missing_ok=True)
    vfp.render_all(project, spec, base_config=BASE_CONFIG, run_dir=RUN_DIR, flows=["edit"])
    with pytest.raises(FlowProfileError):
        vfp.render_all(
            project,
            spec,
            base_config=BASE_CONFIG,
            run_dir=RUN_DIR,
            flows=["edit"],
            fold_check=True,
        )


def test_the_fold_check_flag_is_off_by_default_on_the_command_line() -> None:
    parser = vfp.build_parser()
    explicit = ["--base-config", BASE_CONFIG]
    assert parser.parse_args(["render", "--run-dir", RUN_DIR, *explicit]).fold_check is False
    assert (
        parser.parse_args(["render", "--run-dir", RUN_DIR, "--fold-check", *explicit]).fold_check
        is True
    )
    arm = parser.parse_args(["render-arm", "--run-dir", RUN_DIR, "--arm", "sdxl-10", *explicit])
    assert arm.fold_check is False


PASSING_RECORD = {
    "probe_id": vfp.FOLD_GATE_PROBE_ID,
    "probe_sha256": vfp.FOLD_GATE_PROBE_SHA256,
    "route": "local",
    "stopped": None,
    "gate": {"status": "PASS", "complete_run": True},
}
RECORD_PATH = "runs/vast/test/fold-check-probe-4-27b/results.json"


def _write_record(project: Path, record: object, relative: str = RECORD_PATH) -> None:
    target = project / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(record), encoding="utf-8", newline="\n")


def test_the_probe_four_identity_the_render_gate_pins_is_the_registered_fixture() -> None:
    listed = json.loads((ROOT / "tests/fixtures/fold_risks_preregistered.json").read_text("utf-8"))
    entry = next(item for item in listed["fixtures"] if item["set_id"] == vfp.FOLD_GATE_PROBE_ID)
    assert entry["sha256"] == vfp.FOLD_GATE_PROBE_SHA256
    path = ROOT / entry["file"]
    assert hashlib.sha256(path.read_bytes()).hexdigest() == vfp.FOLD_GATE_PROBE_SHA256


def test_a_complete_passing_probe_four_record_lets_the_fold_check_render(project: Path) -> None:
    _write_record(project, PASSING_RECORD)
    assert vfp.require_passing_fold_gate(project, RECORD_PATH)["gate"]["status"] == "PASS"


@pytest.mark.parametrize(
    "change",
    [
        {"probe_id": "FOLD-RISKS-CHECKER-PROBE-3"},  # another probe
        {"probe_sha256": "0" * 64},  # the pinned file is not the one that ran
        {"route": "claude"},  # not the local checker the rental serves
        {"stopped": "call cap reached"},
        {"gate": {"status": "FAIL", "complete_run": True}},
        {"gate": {"status": "INCOMPLETE", "complete_run": False}},
        {"gate": {"status": "PASS", "complete_run": False}},
        {"gate": {"status": "none_registered"}},
        {"gate": None},
    ],
)
def test_a_record_that_is_not_a_complete_passing_probe_four_run_refuses_the_render(
    project: Path, change: dict[str, Any]
) -> None:
    _write_record(project, {**PASSING_RECORD, **change})
    with pytest.raises(FlowProfileError, match="not a complete, passing"):
        vfp.require_passing_fold_gate(project, RECORD_PATH)


def test_a_missing_unreadable_or_misplaced_record_refuses_the_render(project: Path) -> None:
    with pytest.raises(FlowProfileError, match="needs --fold-check-record"):
        vfp.require_passing_fold_gate(project, None)
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.require_passing_fold_gate(project, RECORD_PATH)
    (project / RECORD_PATH).parent.mkdir(parents=True, exist_ok=True)
    (project / RECORD_PATH).write_text("not json", encoding="utf-8")
    with pytest.raises(FlowProfileError, match="unreadable"):
        vfp.require_passing_fold_gate(project, RECORD_PATH)
    _write_record(project, [PASSING_RECORD])  # a JSON list is no record
    with pytest.raises(FlowProfileError, match="not a complete, passing"):
        vfp.require_passing_fold_gate(project, RECORD_PATH)
    _write_record(project, PASSING_RECORD, "docs/results.json")
    with pytest.raises(FlowProfileError):  # only a file under runs/ counts
        vfp.require_passing_fold_gate(project, "docs/results.json")


def test_the_command_line_renders_with_the_fold_check_only_on_a_passing_record(
    project: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _with_fold_overlay(project)
    _reports(project, _spec())
    base = ["--project-root", str(project), "render", "--run-dir", RUN_DIR, "--flow", "edit"]
    base += ["--base-config", BASE_CONFIG]
    assert vfp.main([*base, "--fold-check"]) == 2  # the flag alone no longer switches the check
    assert "--fold-check-record" in capsys.readouterr().err
    assert vfp.main([*base, "--fold-check-record", RECORD_PATH]) == 2  # a record alone is refused
    assert "only goes with --fold-check" in capsys.readouterr().err
    _write_record(project, {**PASSING_RECORD, "gate": {"status": "FAIL", "complete_run": True}})
    assert vfp.main([*base, "--fold-check", "--fold-check-record", RECORD_PATH]) == 2
    _write_record(project, PASSING_RECORD)
    capsys.readouterr()
    assert vfp.main([*base, "--fold-check", "--fold-check-record", RECORD_PATH]) == 0
    assert '"fold_check": "cross_check"' in capsys.readouterr().out


def test_no_document_or_arm_of_the_committed_spec_lists_the_fold_check_overlay() -> None:
    spec = _spec()
    listed = {overlay for doc in spec.documents.values() for overlay in doc.overlays}
    listed |= {arm.overlay for arm in spec.arms.values()}
    assert vfp.FOLD_CHECK_OVERLAY not in listed
    overlay = yaml.safe_load((ROOT / vfp.FOLD_CHECK_OVERLAY).read_text("utf-8"))
    assert overlay == {
        "requirement_planner": {"edit_fold_check": {"mode": "cross_check", "timeout_seconds": 60.0}}
    }
