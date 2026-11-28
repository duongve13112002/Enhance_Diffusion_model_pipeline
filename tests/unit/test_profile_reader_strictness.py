"""Every reader that merges or re-dumps a profile keeps an empty call limit refused.

R3-CONFIG-CLEANUP A1 fix round 2 (decisions 457, 461). Fail-closed invariant: the profile loader
(``UniqueKeySafeLoader``) refuses an empty value or ``~`` under a call-limit key, and a reader that
loads a profile to merge, re-dump or re-validate it must use that loader. A plain
``yaml.safe_load`` reads the empty value as ``null``, and the re-dumped profile then says "no
limit". The scripts below are the reviewer's probes: each reads a base profile with
``max_paid_calls:`` left empty. CPU only; no model, network or paid call.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib.util
import json
import re
import sys
from argparse import Namespace
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from image_correction import wp8_evaluation
from image_correction.config import load_profile_yaml
from scripts import wp13_qwen_live as wp13
from scripts.retrieval_eval import concept_route_cli as cli

ROOT = Path(__file__).resolve().parents[2]
DEV_TEXT = (ROOT / "configs" / "dev.yaml").read_text(encoding="utf-8")
LIMIT_LINE = re.compile(r"^(?P<indent>\s*)max_paid_calls: 25$", re.MULTILINE)
EMPTY_SPELLINGS = ("", "~")


def with_limit(text: str, value: str) -> str:
    """``text`` with the ``max_paid_calls`` line rewritten (``""`` leaves the key empty)."""

    rewritten, count = LIMIT_LINE.subn(lambda m: f"{m['indent']}max_paid_calls:{value}", text)
    assert count == 1
    return rewritten


def spelled(value: str) -> str:
    return f" {value}" if value else ""


def load_script(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@dataclasses.dataclass(frozen=True)
class Resolved:
    """A resolved-settings double: only the field the concept route rebinds."""

    vlm_source_config_json: str | None


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "project"
    (root / "configs" / "evaluation").mkdir(parents=True)
    (root / "runs").mkdir()
    return root


def write_dev(root: Path, value: str) -> None:
    (root / "configs" / "dev.yaml").write_text(with_limit(DEV_TEXT, spelled(value)), "utf-8")


# --- the shared loader


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_the_shared_loader_refuses_an_empty_call_limit(value: str) -> None:
    with pytest.raises(yaml.YAMLError):
        load_profile_yaml(with_limit(DEV_TEXT, spelled(value)))


@pytest.mark.parametrize("value", ["null", "None", "none"])
def test_the_shared_loader_reads_a_written_null_as_unlimited(value: str) -> None:
    document = load_profile_yaml(with_limit(DEV_TEXT, spelled(value)))

    assert document["vlm_diagnostic"]["max_paid_calls"] is None


def test_the_shared_loader_keeps_a_number_and_the_plain_safe_load_is_the_launderer() -> None:
    assert load_profile_yaml(DEV_TEXT)["vlm_diagnostic"]["max_paid_calls"] == 25
    # The reviewer's probe: a plain load turns the empty value into null; the strict one refuses.
    laundered = yaml.safe_load(with_limit(DEV_TEXT, ""))
    assert laundered["vlm_diagnostic"]["max_paid_calls"] is None


# --- the profile writers (reviewer's probes)


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_wp9_profile_refuses_an_empty_call_limit_in_its_base(project: Path, value: str) -> None:
    wp9 = load_script("wp9_gemini_diagnostic")
    write_dev(project, value)

    with pytest.raises(yaml.YAMLError):
        wp9.main(
            [
                "profile",
                "--base",
                "configs/dev.yaml",
                "--label",
                "strict",
                "--output-root",
                "runs/wp9",
                "--gemini-stages",
                "audit",
            ],
            root=project,
        )

    assert not list((project / "configs" / "evaluation").glob("wp9-*"))


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_wp10_profile_refuses_an_empty_call_limit_in_its_base(
    project: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    wp10 = load_script("wp10_vlm_live_requalification")
    monkeypatch.setattr(wp10, "ROOT", project)
    write_dev(project, value)
    arguments = Namespace(
        base="configs/dev.yaml",
        output_root="runs/wp10",
        thinking="off",
        thinking_budget=None,
        persist_reasoning_text=False,
        label="strict",
    )

    with pytest.raises(yaml.YAMLError):
        wp10.command_profile(arguments)

    assert not list((project / "configs" / "evaluation").glob("wp10-*"))


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_wp13_profile_and_its_freshness_check_refuse_an_empty_call_limit(
    project: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setattr(wp13, "ROOT", project)
    write_dev(project, value)
    arguments = Namespace(base="configs/dev.yaml", seed=7, label="strict", output_root="runs/wp13")

    with pytest.raises(yaml.YAMLError):
        wp13.command_profile(arguments)
    with pytest.raises(yaml.YAMLError):
        wp13._verify_fresh_profile(
            {}, label="strict", output_root=project / "runs" / "wp13", base_path=arguments.base
        )

    assert not list((project / "configs" / "evaluation").glob("wp13-*"))


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_the_evaluation_profile_source_refuses_an_empty_call_limit(
    project: Path, value: str
) -> None:
    write_dev(project, value)

    with pytest.raises(wp8_evaluation.WP8EvaluationError) as refused:
        wp8_evaluation.load_profile_source(project, "configs/dev.yaml")

    assert isinstance(refused.value.__cause__, yaml.YAMLError)


@pytest.mark.parametrize("value", EMPTY_SPELLINGS)
def test_the_concept_route_source_json_refuses_an_empty_call_limit(
    project: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    import image_correction.config as config

    monkeypatch.setattr(config, "load_runtime_settings", lambda path, root: Resolved(None))
    write_dev(project, value)

    with pytest.raises(yaml.YAMLError):
        cli._load_vlm_profile(project, "configs/dev.yaml")


def test_the_concept_route_source_json_carries_a_written_none_as_json_null(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import image_correction.config as config

    monkeypatch.setattr(config, "load_runtime_settings", lambda path, root: Resolved(None))
    write_dev(project, "None")

    source = cli._load_vlm_profile(project, "configs/dev.yaml").vlm_source_config_json

    # A plain safe load would hand the re-validation the text "None", which the model refuses.
    assert json.loads(source or "")["vlm_diagnostic"]["max_paid_calls"] is None


# --- the sweep of yaml readers (the bug class, not the instances)

# Every ``yaml.safe_load`` left in src/ and scripts/ reads a file that is not a runtime profile or
# overlay (a case file, an evidence profile, a harness or tool profile with its own checked
# schema). A new reader must either use ``load_profile_yaml`` or be named here with its reason.
NON_PROFILE_SAFE_LOADS: dict[str, str] = {
    "scripts/negation_vlm_spike.py": "spike profile with its own schema; no call-limit key",
    "scripts/verify_evidence_bindings.py": "reads a profile only to check its bindings; no re-dump",
    "scripts/retrieval_eval/acceptance.py": "retrieval acceptance profile; no call-limit key",
    "scripts/r3_e2e/preflight_check.py": "preflight tool config with its own schema",
    "scripts/r3_e2e/tool_config.py": "verdict-gate tool config; own schema, repeated keys refused",
    "scripts/r3_e2e/pcr2_measure.py": "harness profile; call_budget is an int checked by hand",
    "scripts/r3_e2e/test_ui_launch.py": "launcher profile with its own strict schema; no call key",
    "src/image_correction/host_service_set.py": "host resource set; no call-limit key",
    "src/image_correction/vlm_diagnostic.py": "diagnostic case file; no call-limit key",
}


def safe_load_files() -> set[str]:
    found: set[str] = set()
    for directory in ("src", "scripts"):
        for path in sorted((ROOT / directory).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (
                    isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "safe_load"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "yaml"
                ):
                    found.add(path.relative_to(ROOT).as_posix())
    return found


def test_no_profile_reader_uses_a_plain_safe_load() -> None:
    assert safe_load_files() == set(NON_PROFILE_SAFE_LOADS)


@pytest.mark.parametrize(
    "name",
    [
        "scripts/wp9_gemini_diagnostic.py",
        "scripts/wp10_vlm_live_requalification.py",
        "scripts/wp13_qwen_live.py",
        "scripts/retrieval_eval/concept_route_cli.py",
        "src/image_correction/b3_cluster_smoke.py",
        "src/image_correction/wp8_evaluation.py",
    ],
)
def test_the_profile_merge_and_dump_readers_use_the_shared_loader(name: str) -> None:
    source = (ROOT / name).read_text(encoding="utf-8")

    assert "load_profile_yaml(" in source and "yaml.safe_load(" not in source


def test_the_shared_loader_is_the_single_runtime_profile_entry() -> None:
    source = (ROOT / "src/image_correction/config.py").read_text(encoding="utf-8")

    assert source.count("def load_profile_yaml(") == 1
    assert "raw = load_profile_yaml(encoded.decode" in source
