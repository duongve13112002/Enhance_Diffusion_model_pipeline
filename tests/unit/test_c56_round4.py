"""C3/C4 integration contract and task-scoped fixture regressions; CPU doubles only."""

import ast
import importlib.util
import os
import shlex
import subprocess
import sys
from contextvars import Context
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from tests.fixture_cleanup import (
    OwnedFixtureDirectory,
    fixture_root_for,
    fixture_root_scope,
    resolve_configured_basetemp,
)
from tests.support import config_effect_allowlist as allow
from tests.support import config_effect_scan as scan

ROOT = Path(__file__).resolve().parents[2]


def comparison():
    spec = importlib.util.spec_from_file_location(
        "c56_qwen_comparison", ROOT / "scripts/qwen21_condition_size_compare.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_real_capability_call_includes_required_policy():
    """Evaluate only the owned call expression with a strict labelled capability double."""
    source = (ROOT / "scripts/qwen21_condition_size_compare.py").read_text(encoding="utf-8")
    calls = [
        node
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "_base_capabilities"
    ]
    assert len(calls) == 1

    def required_factory(*args, reference_manifest_required):
        return reference_manifest_required

    expression = compile(ast.Expression(calls[0]), "<owned-capability-call>", "eval")
    for required in (False, True):
        local = SimpleNamespace(reference_manifest_required=required, qwen_prompt_contract=object())
        assert (
            eval(
                expression,
                {
                    "_base_capabilities": required_factory,
                    "identity": object(),
                    "digest": "digest",
                    "entry": {"config_sha256": "digest"},
                    "local": local,
                    "required": required,
                },
            )
            is required
        )


@pytest.mark.parametrize("required", [True, False])
def test_manifest_policy_is_forwarded_without_a_default(monkeypatch, required):
    module = comparison()
    seen = []

    def capabilities(identity, digest, count, concurrent, contract, *, reference_manifest_required):
        seen.append(reference_manifest_required)
        return "labelled capability double"

    monkeypatch.setattr(module, "_base_capabilities", capabilities)
    local = SimpleNamespace(reference_manifest_required=required, qwen_prompt_contract=object())
    assert (
        module._comparison_capabilities(object(), "digest", local) == "labelled capability double"
    )
    assert seen == [required]


@pytest.mark.parametrize("value", [None, 0, "false"])
def test_invalid_manifest_policy_refuses_before_capabilities(monkeypatch, value):
    module = comparison()
    monkeypatch.setattr(
        module, "_base_capabilities", lambda *_a, **_k: pytest.fail("must refuse first")
    )
    with pytest.raises(ValueError):
        module._comparison_capabilities(
            object(), "digest", SimpleNamespace(reference_manifest_required=value)
        )
    with pytest.raises(AttributeError):
        module._comparison_capabilities(object(), "digest", SimpleNamespace())


def test_fixture_root_is_required_and_nondefault(tmp_path):
    with pytest.raises(TypeError):
        OwnedFixtureDirectory.create(tmp_path, "omitted")
    selected = tmp_path / "selected/task/fixtures"
    owned = OwnedFixtureDirectory.create(tmp_path, "owned", fixture_root=selected)
    try:
        assert owned.directory == selected / "owned"
        assert not (tmp_path / ".tmp/tests").exists()
        with pytest.raises(FileExistsError):
            OwnedFixtureDirectory.create(tmp_path, "owned", fixture_root=selected)
    finally:
        owned.cleanup()
    assert not owned.directory.exists()


def test_fixture_context_without_a_root_refuses(tmp_path):
    with pytest.raises(ValueError, match="has not been configured"):
        Context().run(fixture_root_for, tmp_path)


@settings(max_examples=25, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    parts=st.lists(st.text(alphabet="abc012", min_size=1, max_size=6), min_size=1, max_size=3),
    traversal=st.booleans(),
)
def test_generated_fixture_roots_preserve_configured_containment(tmp_path, parts, traversal):
    components = ["node_" + part for part in parts]
    selected = tmp_path.joinpath(*([".."] if traversal else []), *components)
    if traversal:
        with pytest.raises(ValueError):
            OwnedFixtureDirectory.create(tmp_path, "owned", fixture_root=selected)
        return
    before = fixture_root_for(tmp_path)
    with fixture_root_scope(tmp_path, fixture_root=selected):
        assert fixture_root_for(tmp_path) == selected
        owned = OwnedFixtureDirectory.create(tmp_path, "owned", fixture_root=selected)
        try:
            assert owned.directory.is_relative_to(selected)
            assert owned.directory.parent == selected
        finally:
            owned.cleanup()
        assert not owned.directory.exists()
    assert fixture_root_for(tmp_path) == before


@pytest.mark.parametrize("which", ["relative", "outside", "dotdot", "secret"])
def test_invalid_fixture_root_refuses_before_creation(tmp_path, which):
    selected = {
        "relative": Path("relative"),
        "outside": tmp_path.parent / "outside-fixture-root",
        "dotdot": tmp_path / "..",
        "secret": tmp_path / ".SECRETS/no-read",
    }[which]
    with pytest.raises(ValueError):
        OwnedFixtureDirectory.create(tmp_path, "owned", fixture_root=selected)
    assert not selected.exists() if which not in {"dotdot", "relative"} else True


def test_a_relative_basetemp_resolves_against_the_invocation_directory(tmp_path: Path) -> None:
    start = tmp_path / "start"
    resolved = resolve_configured_basetemp(".tmp/pytest", start)

    assert resolved == start / ".tmp" / "pytest" and resolved.is_absolute()
    with fixture_root_scope(tmp_path, fixture_root=resolved):
        assert fixture_root_for(tmp_path) == resolved


def test_an_absolute_basetemp_is_unchanged_whatever_the_invocation_directory(
    tmp_path: Path,
) -> None:
    given = tmp_path / "chosen" / "bt"

    assert resolve_configured_basetemp(given, tmp_path / "elsewhere") == given
    assert resolve_configured_basetemp(str(given), tmp_path / "elsewhere") == given


@pytest.mark.parametrize("given", ["../x", "a/../b", "a/b/..", "..", "./../x"])
def test_a_dotdot_basetemp_is_refused_before_joining(tmp_path: Path, given: str) -> None:
    with pytest.raises(ValueError, match=r"no '\.\.'"):
        resolve_configured_basetemp(given, tmp_path)
    with pytest.raises(ValueError, match=r"no '\.\.'"):
        resolve_configured_basetemp(str(tmp_path / given), tmp_path)


def test_a_relative_invocation_directory_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must be absolute"):
        resolve_configured_basetemp(".tmp/pytest", Path("relative/start"))


def test_a_resolved_relative_basetemp_outside_the_project_root_is_still_refused(
    tmp_path: Path,
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    outside = resolve_configured_basetemp("task/bt", tmp_path)  # tmp_path is above ``project``

    with pytest.raises(ValueError, match="inside the project root"):
        fixture_root_scope(project, fixture_root=outside).__enter__()


@settings(max_examples=40, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    parts=st.lists(st.sampled_from(["a", "b", "..", ".", "node_1", "bt"]), min_size=1, max_size=4),
    absolute=st.booleans(),
)
def test_property_a_resolved_basetemp_is_absolute_and_never_contains_dotdot(
    tmp_path: Path, parts: list[str], absolute: bool
) -> None:
    given = (tmp_path if absolute else Path()).joinpath(*parts)
    if ".." in parts:
        with pytest.raises(ValueError):
            resolve_configured_basetemp(given, tmp_path)
        return
    resolved = resolve_configured_basetemp(given, tmp_path)
    assert resolved.is_absolute() and ".." not in resolved.parts
    assert resolved == given if absolute else resolved.is_relative_to(tmp_path)


def test_a_fixture_root_that_differs_from_pytests_basetemp_is_refused(tmp_path: Path) -> None:
    from tests import conftest as hooks

    class Factory:
        def getbasetemp(self) -> Path:
            return tmp_path / "somewhere-else"

    configuration = SimpleNamespace(
        option=SimpleNamespace(basetemp=str(tmp_path / "chosen")),
        invocation_params=SimpleNamespace(dir=tmp_path),
        _tmp_path_factory=Factory(),
    )
    before = (len(hooks._FIXTURE_ROOT_SCOPES), fixture_root_for(ROOT))

    with pytest.raises(pytest.UsageError, match="differs from pytest's resolved"):
        # A labelled test double: the hook reads only these three attributes of the session.
        hooks.pytest_sessionstart(cast(pytest.Session, SimpleNamespace(config=configuration)))

    # The refused root is released again: no scope stays registered and the binding is restored.
    assert (len(hooks._FIXTURE_ROOT_SCOPES), fixture_root_for(ROOT)) == before


def _child_pytest(tmp_path: Path, basetemp: str) -> subprocess.CompletedProcess[str]:
    source_root = (ROOT / "src").as_posix()
    environment = os.environ.copy()
    environment.update(PYTHONPATH=source_root, PYTHONNOUSERSITE="1", PYTHONDONTWRITEBYTECODE="1")
    command = [
        sys.executable, "-s", "-B", "-X", "faulthandler", "-m", "pytest", "-q",
        "-p", "no:cacheprovider", "-o", f"pythonpath={source_root}", f"--basetemp={basetemp}",
        f"{Path(__file__).resolve()}::test_fixture_context_without_a_root_refuses",
    ]  # fmt: skip
    return subprocess.run(
        command, cwd=ROOT, env=environment, capture_output=True, text=True, timeout=120
    )


def test_pytest_started_with_a_relative_basetemp_reaches_collection_and_passes(
    tmp_path: Path,
) -> None:
    relative = os.path.relpath(tmp_path / "child-temp", ROOT)
    assert not Path(relative).is_absolute() and ".." not in Path(relative).parts

    child = _child_pytest(tmp_path, relative)

    assert child.returncode == 0, child.stdout + child.stderr
    assert "1 passed" in child.stdout and "INTERNALERROR" not in child.stdout + child.stderr


@pytest.mark.parametrize("given", ["../outside-basetemp", "child-temp/../escape"])
def test_pytest_started_with_a_dotdot_basetemp_stops_before_collecting(
    tmp_path: Path, given: str
) -> None:
    child = _child_pytest(tmp_path, given)

    assert child.returncode != 0
    assert "no '..'" in child.stdout + child.stderr and "passed" not in child.stdout
    assert not (ROOT.parent / "outside-basetemp").exists()


def test_configured_root_intersection_keeps_nested_fixture_projects_in_task(tmp_path):
    selected = tmp_path / "task"
    nested = selected / "nested"
    with fixture_root_scope(tmp_path, fixture_root=selected):
        nested.mkdir()
        assert fixture_root_for(tmp_path) == selected
        assert fixture_root_for(nested) == nested
        with pytest.raises(ValueError):
            fixture_root_for(tmp_path / "unrelated")


@pytest.mark.parametrize(
    "body",
    [
        "return source_resample",
        "return strategy.source_resample",
        "return resize(image, source_resample)",
        "return strategy['source_resample']",
        "return source_resample(strategy)",
        "return getattr(strategy, 'source_resample')",
        "return strategy.get('source_resample')",
        "return accessor(strategy, f'{prefix}source_resample')",
    ],
)
def test_mapped_resample_consumer_requires_a_real_load(body):
    index = scan.ProjectIndex(
        {
            "image_correction.consumer": (
                "image_correction/consumer.py",
                "def consume(strategy, image, source_resample):\n    " + body,
                False,
            )
        }
    )
    module = index.modules["image_correction.consumer"]
    assert scan.reads_field_by_name(module, module.functions["consume"], "source_resample")


@pytest.mark.parametrize(
    "body",
    [
        "source_resample = 'unused'",
        "strategy.source_resample = 'unused'",
        "return dict(source_resample='unused')",
        "unused = 'source_resample'",
        "'source_resample'",
        "unused = f'{prefix}source_resample'",
    ],
)
def test_mapping_cannot_be_approved_by_a_store_or_keyword_label(body):
    index = scan.ProjectIndex(
        {
            "image_correction.consumer": (
                "image_correction/consumer.py",
                "def consume(strategy):\n    " + body,
                False,
            )
        }
    )
    module = index.modules["image_correction.consumer"]
    assert not scan.reads_field_by_name(module, module.functions["consume"], "source_resample")


def test_only_real_consumer_rows_replace_obsolete_wp8_exemptions():
    rows = {row[0]: row for row in allow.CONSUMER_MAPPINGS}
    assert {
        "config.EditorServiceSelectionSettings.verify_with_diagnostic_support",
        "config.GenerationStoreSettings.max_resumes_bound",
    } <= rows.keys()
    assert rows["config.EditorServiceSelectionSettings.verify_with_diagnostic_support"][1:3] == (
        "correction_composition.py",
        "ReviewedCorrectionComposer.compose",
    )
    assert rows["config.GenerationStoreSettings.max_resumes_bound"][1:3] == (
        "generation_jobs.py",
        "GenerationStoreLimits.__post_init__",
    )
    obsolete = {"wp8_contracts.GenerationSettings.quality_generations_per_row"}
    assert not obsolete & {row.key for row in allow.EXEMPTIONS}
    # Decision 636 implements the residency cap: its consumer is the WP8 live harness.
    implemented = [
        row
        for row in allow.EXEMPTIONS
        if row.key == "wp8_contracts.ResourceSettings.max_resident_heavy_models"
    ]
    assert [row.category for row in implemented] == [
        "consumed-by-tool:src/image_correction/wp8_live.py"
    ]
    assert "config.CorrectionPreservationSettings.source_resample" not in rows


def test_displayed_base_profile_matches_the_real_shell_forward(tmp_path):
    # Use the explicitly configured platform-specific Bash, without running services.
    bash = os.environ.get("C56_BASH_EXECUTABLE")
    if not bash:
        pytest.skip("C56_BASH_EXECUTABLE is required for this shell contract test")
    text = (ROOT / "scripts/vast/run_flow.sh").read_text(encoding="utf-8")
    block = text[text.index('if [ -n "${ARM}" ]; then') : text.index("# Service keys:")]
    script = tmp_path / "display.sh"
    script.write_text(
        'set -eu\nflow_profile() { printf "%s\\n" "$@" > "$ARGS_FILE"; '
        'printf \'{"status": "rendered"}\\n\'; }\n'
        "die() { exit 2; }\n" + block,
        encoding="utf-8",
    )
    env = dict(
        os.environ,
        ARM="selected-arm",
        RUN_DIR="runs/selected run",
        VAST_PROFILE_OUT="configs/selected profile.yaml",
        LOG_DIR=str(tmp_path),
        ARGS_FILE=str(tmp_path / "args"),
    )
    displayed = subprocess.run(
        [bash, "--noprofile", "--norc", str(script)],
        env={**env, "DRY_RUN": "1"},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    subprocess.run(
        [bash, "--noprofile", "--norc", str(script)],
        env={**env, "DRY_RUN": "0"},
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    assert (
        shlex.split(displayed.stdout)[2:]
        == (tmp_path / "args").read_text(encoding="utf-8").splitlines()
    )
