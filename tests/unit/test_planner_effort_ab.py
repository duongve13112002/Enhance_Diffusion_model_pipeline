"""The planner effort A/B script (decision 540): design, pins, profiles and rule; no network."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from image_correction.config import MAX_CONFIG_BYTES, RuntimeSettings
from tests.support.tracked_configs import tracked_configs

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "planner_effort_ab.py"
OVERLAY = ROOT / "configs/overlays/planner-effort-ab.example.yaml"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("planner_effort_ab", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ab = load_script()


@pytest.mark.parametrize("input_name", ["base", "overlay", "window"])
def test_each_arm_input_has_the_runtime_profile_byte_bound(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, input_name: str
) -> None:
    import yaml

    directory = tmp_path / "configs"
    directory.mkdir()
    files = {name: directory / (name + ".yaml") for name in ("base", "overlay", "window")}
    raw = {"claude": {"role_inference": {"planner": {}}, "ledger": {"role_limits": {}}}}
    files["base"].write_text(yaml.safe_dump(raw), encoding="utf-8", newline="\n")
    for name in ("overlay", "window"):
        files[name].write_text("{}\n", encoding="utf-8", newline="\n")
    files[input_name].write_bytes(b"#" * (MAX_CONFIG_BYTES + 1))
    monkeypatch.setattr(ab, "BASE_PROFILE", "configs/base.yaml")
    monkeypatch.setattr(ab, "OVERLAY_PATH", "configs/overlay.yaml")
    design = {"arms": [{"arm": "low", "effort": "low"}], "max_calls": 1}
    with pytest.raises(ab.AbError, match="configuration byte limit"):
        ab.arm_profile(tmp_path, design, "low", window_overlay="configs/window.yaml")


def test_arm_reader_accepts_the_exact_profile_byte_boundary(tmp_path: Path) -> None:
    directory = tmp_path / "configs"
    directory.mkdir()
    prefix = b"key: value\n#"
    (directory / "boundary.yaml").write_bytes(prefix + b" " * (MAX_CONFIG_BYTES - len(prefix)))
    assert ab._read_profile(tmp_path, "configs/boundary.yaml") == {"key": "value"}


@pytest.fixture
def manifest() -> dict[str, Any]:
    return ab.load_manifest(ROOT)


def test_the_manifest_is_the_pinned_artifact(tmp_path: Path) -> None:
    data = (ROOT / ab.MANIFEST_PATH).read_bytes()
    assert b"\r" not in data
    assert hashlib.sha256(data).hexdigest() == ab.MANIFEST_SHA256
    copied = tmp_path / ab.MANIFEST_PATH
    copied.parent.mkdir(parents=True)
    copied.write_bytes(data + b" ")
    with pytest.raises(ab.AbError, match="pinned digest"):
        ab.load_manifest(tmp_path)


def test_the_design_is_ten_prompts_in_both_arms_within_twenty_calls(
    manifest: dict[str, Any],
) -> None:
    cases = manifest["cases"]
    assert manifest["max_calls"] == 20 == len(manifest["order"]) == 2 * len(cases) == 20
    assert [arm["arm"] for arm in manifest["arms"]] == ["medium", "low"]
    assert {arm["arm"]: arm["effort"] for arm in manifest["arms"]} == {
        "medium": "medium",
        "low": "low",
    }
    ids = [case["case_id"] for case in cases]
    # The pre-registered requirements of the brief: the two scout cases, more than one language,
    # at least two quoted-text prompts.
    assert {"gen-vn-02", "e2e-027"} <= set(ids)
    assert len({case["language"] for case in cases}) >= 3
    prompts = ab.resolve_prompts(ROOT, manifest)
    assert sum(1 for text in prompts.values() if '"' in text or "'" in text) >= 2
    # Arm order alternates, so a drift in time or load does not fall on one arm.
    first = [manifest["order"][index][1] for index in range(0, 20, 2)]
    assert first.count("medium") == first.count("low") == 5


def test_a_changed_or_missing_order_is_refused(tmp_path: Path, manifest: dict[str, Any]) -> None:
    def load(changed: dict[str, Any]) -> None:
        target = tmp_path / ab.MANIFEST_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(changed).encode()
        target.write_bytes(data)
        ab.load_manifest(tmp_path, pinned_sha256=hashlib.sha256(data).hexdigest())

    load(manifest)
    for broken in (
        {**manifest, "order": manifest["order"][:-1]},
        {**manifest, "order": [*manifest["order"][:-1], manifest["order"][0]]},
        {**manifest, "max_calls": 21},
        {**manifest, "schema_version": "other"},
    ):
        with pytest.raises(ab.AbError):
            load(broken)


def test_an_edited_prompt_is_refused(tmp_path: Path, manifest: dict[str, Any]) -> None:
    for plan in {case["plan"] for case in manifest["cases"]}:
        document = json.loads((ROOT / plan).read_text(encoding="utf-8"))
        for case in document["cases"]:
            if case["case_id"] == "gen-vn-02":
                case["prompt"] += " "
        target = tmp_path / plan
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ab.AbError, match="gen-vn-02"):
        ab.resolve_prompts(tmp_path, manifest)


@pytest.mark.parametrize("arm", ["medium", "low"])
def test_each_arm_profile_validates_and_makes_only_the_pre_registered_calls(
    manifest: dict[str, Any], arm: str
) -> None:
    raw = ab.arm_profile(ROOT, manifest, arm)
    settings = RuntimeSettings.model_validate(raw)
    ab.check_arm_settings(settings, manifest, arm)
    claude = settings.claude
    assert claude is not None
    assert claude.role_inference.planner.effort == arm
    assert claude.role_inference.planner.thinking_display == "summarized"
    assert claude.max_output_tokens == 16384
    assert claude.ledger.path == "./runs/claude-provider/call-ledger-planner-effort-ab.sqlite3"
    assert claude.evidence_directory == "./runs/claude-provider/evidence-planner-effort-ab"
    # Only the planner row asks for summaries; every other declared role keeps its text omitted.
    # The opt-in rows of T64 (slices B and C) are absent from this profile.
    rows = {
        name: getattr(claude.role_inference, name)
        for name in type(claude.role_inference).model_fields
    }
    absent = {name for name, row in rows.items() if row is None}
    assert absent <= {"edit_concept_select", "reference_judge", "mark_inventory"}
    others = [
        row.thinking_display for name, row in rows.items() if name != "planner" and row is not None
    ]
    assert set(others) == {"omitted"}


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c["roles"]["planner_primary"].update(repair_attempts=1),
        lambda c: c.update(sdk_max_retries=1),
        lambda c: c["role_inference"]["planner"].update(thinking_display="omitted"),
        lambda c: c["role_inference"]["planner"].update(effort="high"),
        lambda c: c["ledger"].update(max_successful_calls=21),
        lambda c: c["escalation"].update(enabled=True),
    ],
)
def test_a_profile_that_would_make_other_calls_is_refused(
    manifest: dict[str, Any], change: Any
) -> None:
    raw = ab.arm_profile(ROOT, manifest, "low")
    try:
        change(raw["claude"])
        settings = RuntimeSettings.model_validate(raw)
    except ValueError:
        return  # refused by the schema already
    with pytest.raises(ab.AbError):
        ab.check_arm_settings(settings, manifest, "low")


def test_the_summarized_thinking_is_only_in_this_overlay() -> None:
    summarized = {
        path.relative_to(ROOT).as_posix()
        for path in {*tracked_configs(ROOT, "*.yaml"), OVERLAY}
        if "thinking_display: summarized" in path.read_text(encoding="utf-8")
        and not path.name.endswith(".local.yaml")
    }
    assert summarized == {"configs/overlays/planner-effort-ab.example.yaml"}


def cell(case: str, arm: str, **fields: Any) -> dict[str, Any]:
    base = {
        "case_id": case,
        "arm": arm,
        "trusted": True,
        "coverage": "trusted",
        "stop_reason": "end_turn",
        "output_tokens": 3000 if arm == "medium" else 1500,
    }
    return base | fields


def design(manifest: dict[str, Any], **per: dict[str, Any]) -> list[dict[str, Any]]:
    """Every cell of the design; ``per`` maps ``"case/arm"`` to the fields that differ."""

    return [cell(case, arm, **per.get(f"{case}/{arm}", {})) for case, arm in manifest["order"]]


def test_the_rule_adopts_low_only_when_all_four_checks_hold(manifest: dict[str, Any]) -> None:
    verdict = ab.decide(design(manifest), manifest)
    assert verdict["verdict"] == "adopt_low_for_planner" and all(verdict["checks"].values())
    assert verdict["median_output_tokens"] == {"medium": 3000.0, "low": 1500.0}


@pytest.mark.parametrize(
    ("per", "failed"),
    [
        # a: trusted lower, and a prompt trusted at medium lost at low.
        ({"gen-vn-02/low": {"trusted": False}}, "a_trusted_not_lower_and_none_lost"),
        # a: the counts tie, but a different prompt lost its trust.
        (
            {"gen-vn-02/low": {"trusted": False}, "e2e-027/medium": {"trusted": False}},
            "a_trusted_not_lower_and_none_lost",
        ),
        # b: coverage lower while trust holds.
        ({"gen-cnt-02/low": {"coverage": "needs_review"}}, "b_coverage_not_lower"),
        # c: one max_tokens stop at low.
        ({"extra-gen-24/low": {"stop_reason": "max_tokens"}}, "c_no_max_tokens_stop_at_low"),
        # d: the median does not drop.
        (
            {f"{case}/low": {"output_tokens": 3000} for case in ("gen-vn-02", "e2e-027")}
            | {
                f"{case}/low": {"output_tokens": 4000}
                for case in ("extra-gen-15", "gen-neg-03", "gen-cnt-02", "gen-rel-03")
            },
            "d_median_output_tokens_lower",
        ),
    ],
)
def test_each_check_alone_keeps_medium(
    manifest: dict[str, Any], per: dict[str, Any], failed: str
) -> None:
    verdict = ab.decide(design(manifest, **per), manifest)
    assert verdict["verdict"] == "keep_medium" and verdict["checks"][failed] is False


def test_low_may_trust_a_prompt_medium_did_not(manifest: dict[str, Any]) -> None:
    verdict = ab.decide(design(manifest, **{"gen-vn-02/medium": {"trusted": False}}), manifest)
    assert verdict["verdict"] == "adopt_low_for_planner"


def test_an_incomplete_or_failed_run_never_adopts_low(manifest: dict[str, Any]) -> None:
    rows = design(manifest)
    assert ab.decide(rows[:-1], manifest)["verdict"] == "keep_medium"
    failed = copy.deepcopy(rows)
    failed[3] = {"case_id": failed[3]["case_id"], "arm": failed[3]["arm"], "error": "RuntimeError"}
    verdict = ab.decide(failed, manifest)
    assert verdict["verdict"] == "keep_medium" and verdict["complete"] is False
    unmeasured = design(manifest, **{"gen-vn-02/low": {"output_tokens": None}})
    assert ab.decide(unmeasured, manifest)["checks"]["d_median_output_tokens_lower"] is False


def test_the_dry_run_checks_everything_and_sends_nothing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    assert asyncio.run(ab.run(False, 0, ROOT / ".tmp/never-written", "effort-ab")) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry_run" and len(report["planned_calls"]) == 20
    assert report["manifest_sha256"] == ab.MANIFEST_SHA256
    assert not (ROOT / ".tmp/never-written").exists()


# Decision 547: the two-call e2e-027 retest of the V20 planner prompt, in its own window.

RETEST = "v20-e2e027"


def retest_manifest() -> dict[str, Any]:
    path, sha256, _, _ = ab.DESIGNS[RETEST]
    return ab.load_manifest(ROOT, pinned_sha256=sha256, path=path)


def test_the_retest_manifest_is_a_pinned_two_call_design_on_the_failed_case(
    tmp_path: Path,
) -> None:
    path, sha256, overlay, _ = ab.DESIGNS[RETEST]
    data = (ROOT / path).read_bytes()
    assert b"\r" not in data and hashlib.sha256(data).hexdigest() == sha256
    manifest = retest_manifest()
    assert manifest["max_calls"] == 2 == len(manifest["order"])
    assert [case["case_id"] for case in manifest["cases"]] == ["e2e-027"]
    assert manifest["authorizing_decision"] == "547" and manifest["model_id"] == "claude-haiku-5-5"
    # The very prompt of the first A/B is retested, under the V20 planner prompt.
    first = ab.load_manifest(ROOT)
    scout = {case["case_id"]: case for case in first["cases"]}["e2e-027"]
    assert manifest["cases"][0]["prompt_sha256"] == scout["prompt_sha256"]
    assert "'BAKERY'" in ab.resolve_prompts(ROOT, manifest)["e2e-027"]
    copied = tmp_path / path
    copied.parent.mkdir(parents=True)
    copied.write_bytes(data + b" ")
    with pytest.raises(ab.AbError, match="pinned digest"):
        ab.load_manifest(tmp_path, pinned_sha256=sha256, path=path)
    assert overlay is not None and (ROOT / overlay).is_file()


@pytest.mark.parametrize("arm", ["medium", "low"])
def test_the_retest_profiles_validate_and_use_their_own_window(arm: str) -> None:
    manifest = retest_manifest()
    overlay = ab.DESIGNS[RETEST][2]
    raw = ab.arm_profile(ROOT, manifest, arm, window_overlay=overlay)
    settings = RuntimeSettings.model_validate(raw)
    ab.check_arm_settings(settings, manifest, arm)
    claude = settings.claude
    assert claude is not None
    assert claude.ledger.max_successful_calls == claude.ledger.role_limits.planner == 2
    own = "./runs/claude-provider/call-ledger-planner-v20-e2e027-retest.sqlite3"
    assert claude.ledger.path == own
    assert claude.evidence_directory == "./runs/claude-provider/evidence-planner-v20-e2e027-retest"
    # The first A/B window is a different ledger file and stays untouched.
    first = ab.arm_profile(ROOT, ab.load_manifest(ROOT), arm)
    assert first["claude"]["ledger"]["path"] != claude.ledger.path
    assert first["claude"]["evidence_directory"] != claude.evidence_directory
    assert claude.role_inference.planner.effort == arm and claude.escalation.enabled is False


def test_the_retest_window_overlay_sets_only_the_two_paths() -> None:
    import yaml

    overlay = yaml.safe_load(
        (ROOT / ab.DESIGNS[RETEST][2]).read_text(encoding="utf-8")  # type: ignore[arg-type]
    )
    assert overlay == {
        "claude": {
            "ledger": {"path": overlay["claude"]["ledger"]["path"]},
            "evidence_directory": overlay["claude"]["evidence_directory"],
        }
    }


def test_the_retest_dry_run_plans_exactly_two_calls_and_sends_nothing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    assert asyncio.run(ab.run(False, 0, ROOT / ".tmp/never-written", RETEST)) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "dry_run" and report["design"] == RETEST
    assert [(call["case_id"], call["arm"]) for call in report["planned_calls"]] == [
        ("e2e-027", "medium"),
        ("e2e-027", "low"),
    ]
    assert report["manifest_sha256"] == ab.DESIGNS[RETEST][1]


@pytest.mark.parametrize("calls", [0, 3, -1])
def test_a_live_retest_without_a_valid_call_cap_stops_before_any_file_or_call(
    tmp_path: Path, calls: int
) -> None:
    with pytest.raises(ab.AbError, match="max-calls"):
        asyncio.run(ab.run(True, calls, tmp_path / "out", RETEST))
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("calls", [0, 21, -1])
def test_a_live_run_without_a_valid_call_cap_stops_before_any_file_or_call(
    tmp_path: Path, calls: int
) -> None:
    with pytest.raises(ab.AbError, match="max-calls"):
        asyncio.run(ab.run(True, calls, tmp_path / "out", "effort-ab"))
    assert not (tmp_path / "out").exists()
    for arm in ("medium", "low"):
        assert not (ROOT / ab.ARM_PROFILE.format(arm=arm)).exists()
