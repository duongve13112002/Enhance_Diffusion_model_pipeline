"""R3-GPU-PREP: the runbook's derived profiles E and B load through the real loader.

The runbook derives two ignored profiles from the tracked INT example by exact-once text flips.
This test extracts the same `$flipsE` and `$flipsB` arrays from the runbook, applies them with the
same exact-once rule and loads both results with `load_runtime_settings`. A flip set that builds
a profile the loader refuses (the R1 defect: reference generation enabled while the listener
frame was too small) fails here instead of at the GPU batch. No service or model is started.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest
import yaml

from image_correction.config import ConfigurationError, load_runtime_settings
from image_correction.editor_worker_protocol import minimum_reference_request_frame_bytes

ROOT = Path(__file__).resolve().parents[2]
RUNBOOK = ROOT / "tasks" / "R3_GPU_BATCH_RUNBOOK.md"
EXAMPLE = ROOT / "configs" / "evaluation" / "r3-gen-8gb.example.yaml"
PROFILE_E = "configs/evaluation/r3-gen-8gb-e2e.local.yaml"
PROFILE_B = "configs/evaluation/r3-gen-8gb-e2e-reference.local.yaml"
CORRECTION_EXAMPLE = ROOT / "configs" / "evaluation" / "r3-gen-8gb-correction.example.yaml"
PROFILE_C = "configs/evaluation/r3-gen-8gb-e2e-correction.local.yaml"
# One PowerShell string literal: double-quoted with backtick escapes, or single-quoted with ''.
LITERAL = re.compile(r"\"((?:[^\"`]|`.)*)\"|'((?:[^']|'')*)'")
Flip = tuple[str, str]


def powershell_array(source: str, name: str) -> str:
    """Return the body of `$name = @( ... )` up to the closing parenthesis at column 0."""

    match = re.search(rf"^\${name} = @\(\n(.*?)\n\)$", source, re.DOTALL | re.MULTILINE)
    assert match is not None, f"{name} array not found in the runbook"
    return match.group(1)


def decode(double: str | None, single: str | None) -> str:
    if double is not None:
        return re.sub(r"`(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), double)
    assert single is not None
    return single.replace("''", "'")


def runbook_flips(name: str) -> list[Flip]:
    body = powershell_array(RUNBOOK.read_text(encoding="utf-8"), name)
    literals = [decode(m.group(1), m.group(2)) for m in LITERAL.finditer(body)]
    assert literals and len(literals) % 2 == 0, f"{name} must hold old/new pairs"
    return [(literals[i], literals[i + 1]) for i in range(0, len(literals), 2)]


def apply_flips(text: str, flips: list[Flip]) -> str:
    """The runbook's Apply-Flips: every anchor must match exactly once."""

    for old, new in flips:
        assert text.count(old) == 1, f"anchor matched {text.count(old)} times: {old[:60]!r}"
        text = text.replace(old, new)
    return text


def write_profile(root: Path, relative: str, text: str) -> None:
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8", newline="\n")
    # The 8 GB example enables Claude escalation (decision 296d): its pinned snapshot must exist.
    snapshot = ROOT / "configs/providers/claude-capabilities-20261008.json"
    copy = root / "configs/providers" / snapshot.name
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(snapshot.read_bytes())


def listener(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["editor"]["local_services"]["flux2-klein"]
    return block


def client(raw: dict[str, Any]) -> dict[str, Any]:
    block: dict[str, Any] = raw["generation_pipeline"]["generators"]["flux2-klein"]["client"]
    return block


@pytest.fixture(scope="module")
def example_text() -> str:
    return EXAMPLE.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def text_e(example_text: str) -> str:
    return apply_flips(example_text, runbook_flips("flipsE"))


@pytest.fixture(scope="module")
def text_b(text_e: str) -> str:
    return apply_flips(text_e, runbook_flips("flipsB"))


def test_runbook_flip_arrays_have_the_expected_shape() -> None:
    # Four value flips plus the decision-1011 role bindings of the roles they turn on.
    assert len(runbook_flips("flipsE")) == 5
    assert len(runbook_flips("flipsB")) == 3
    for old, new in runbook_flips("flipsE") + runbook_flips("flipsB"):
        assert old != new


def test_profile_e_loads_text_only(tmp_path: Path, text_e: str) -> None:
    write_profile(tmp_path, PROFILE_E, text_e)
    resolved = load_runtime_settings(PROFILE_E, tmp_path)
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled is True
    raw = yaml.safe_load(text_e)
    assert raw["generation_pipeline"]["enhancement"]["mode"] == "vlm"
    assert listener(raw)["images_generations"]["mode"] == "qualification"
    assert client(raw)["request"]["mode"] == "qualification"
    assert listener(raw)["reference_generation"]["enabled"] is False
    assert client(raw)["reference_generation"]["enabled"] is False


def test_profile_b_loads_with_a_frame_that_holds_a_reference_request(
    tmp_path: Path, text_b: str
) -> None:
    write_profile(tmp_path, PROFILE_B, text_b)
    resolved = load_runtime_settings(PROFILE_B, tmp_path)
    assert resolved.settings.generation_pipeline is not None
    raw = yaml.safe_load(text_b)
    block = listener(raw)
    assert block["reference_generation"]["enabled"] is True
    assert client(raw)["reference_generation"]["enabled"] is True
    assert block["worker_max_frame_bytes"] >= minimum_reference_request_frame_bytes(
        max_request_body_bytes=block["max_request_body_bytes"],
        max_batch_size=block["max_batch_size"],
    )
    # B changes nothing else the E profile set.
    assert block["images_generations"]["mode"] == "qualification"
    assert raw["generation_pipeline"]["enabled"] is True


def test_reference_switches_without_the_frame_flip_are_refused(tmp_path: Path, text_e: str) -> None:
    """Control for R1: the reference flips alone must not load."""

    switches_only = [
        flip for flip in runbook_flips("flipsB") if "worker_max_frame_bytes" not in flip[0]
    ]
    assert len(switches_only) == 2
    write_profile(tmp_path, PROFILE_B, apply_flips(text_e, switches_only))
    with pytest.raises(ConfigurationError):
        load_runtime_settings(PROFILE_B, tmp_path)


def test_a_flip_that_does_not_match_exactly_once_is_refused(example_text: str) -> None:
    with pytest.raises(AssertionError, match="matched 0 times"):
        apply_flips(example_text, [("no such anchor\n", "x\n")])
    # The bare images_generations line also appears in the Qwen blocks, so it is not unique.
    with pytest.raises(AssertionError, match=r"matched [2-9]"):
        apply_flips(example_text, [("      images_generations:\n        mode: disabled\n", "x\n")])


def test_profile_c_is_e_with_generate_then_correct_and_loads(tmp_path: Path, text_e: str) -> None:
    """The correction-on arm applies the E flips to the correction example (R3-CORRECT-HTTP)."""

    text_c = apply_flips(CORRECTION_EXAMPLE.read_text(encoding="utf-8"), runbook_flips("flipsE"))
    write_profile(tmp_path, PROFILE_C, text_c)
    resolved = load_runtime_settings(PROFILE_C, tmp_path)
    pipeline = resolved.settings.generation_pipeline
    assert pipeline is not None and pipeline.enabled is True
    correction = pipeline.correction
    assert correction is not None and correction.mode == "after_generation"
    assert correction.provider_profile_id in (resolved.settings.editor.openai_images_routes or {})
    raw_c, raw_e = yaml.safe_load(text_c), yaml.safe_load(text_e)
    # Generate-then-correct reuses the generation bundle for a correction job that runs after the
    # generation job, so the bundle lifetimes are the only other difference (R3-BUNDLE-TTL fix
    # round 1): they must cover generation + correction job deadlines plus the margin.
    lifetimes = ("max_age_seconds", "min_rights_validity_seconds")
    auto_c, auto_e = raw_c["knowledge"]["auto_bundle"], raw_e["knowledge"]["auto_bundle"]
    for key in lifetimes:
        assert auto_c[key] > auto_e[key]
    for raw in (raw_c, raw_e):
        raw.pop("profile")
        raw["generation_pipeline"].pop("correction")
        for key in lifetimes:
            raw["knowledge"]["auto_bundle"].pop(key)
    # Only the edit profile's planning gate holds the catalogue wait (coldstart, decision 1075),
    # and the drain holds that gate.
    for raw, planning, drain in ((raw_c, 2595.0, 2595), (raw_e, 720.0, 1400)):
        assert raw["correction"]["service"].pop("planning_timeout_seconds") == planning
        assert raw["scaling"].pop("drain_deadline_seconds") == drain
    assert raw_c == raw_e
