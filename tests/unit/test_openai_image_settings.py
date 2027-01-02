"""The ``openai_image`` profile block: completeness, refusals, geometry and job grants."""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import RuntimeSettings
from image_correction.openai_image_settings import (
    MANIFEST_SCHEMA,
    OFFICIAL_API_BASE,
    ModelLimits,
    OpenAIImageSettings,
    data_url_characters,
    parse_size,
)
from image_correction.paths import ProjectPaths
from tests.support.tracked_configs import tracked_configs
from tests.unit.test_openai_vlm import profile as vlm_profile

ROOT = Path(__file__).parents[2]
OVERLAY = ROOT / "configs/overlays/openai-image.example.yaml"
EXAMPLE: dict[str, Any] = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))["openai_image"]


def sha(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def change(raw: dict[str, Any], path: str, value: Any) -> None:
    *parents, last = path.split(".")
    node: Any = raw
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    node[last] = value


def block(**changes: Any) -> dict[str, Any]:
    """The example in qualification mode. ``a__b`` names the nested key ``a.b``."""
    raw = copy.deepcopy(EXAMPLE)
    raw.update(mode="qualification", image_transfer_policy="per_job_opt_in")
    if "max_input_image_bytes" in changes:
        # A mask is an input picture too, so its limit follows a smaller one.
        limit = min(raw["max_mask_bytes"], changes["max_input_image_bytes"])
        changes.setdefault("max_mask_bytes", limit)
    for name, value in changes.items():
        change(raw, name.replace("__", "."), value)
    transfer = raw["reference_transfer"]
    for field, ceiling in (
        ("max_transfer_bytes", raw["max_input_image_bytes"]),
        ("max_total_transfer_bytes", raw["max_request_bytes"] // 4 * 3),
        ("max_pixels", raw["max_input_pixels"]),
    ):
        if f"reference_transfer__{field}" not in changes and type(ceiling) is int:
            transfer[field] = min(transfer[field], ceiling)
    if "reference_transfer__max_transfer_bytes" not in changes:
        transfer["max_transfer_bytes"] = min(
            transfer["max_transfer_bytes"], transfer["max_total_transfer_bytes"]
        )
    return raw


def grant(
    prompt: str,
    job_id: str = "job-a",
    *,
    operation: str = "generation",
    parent_id: str | None = None,
    images: tuple[bytes, ...] = (),
) -> dict[str, Any]:
    roles = ["source"] + ["reference"] * (len(images) - 1)
    return {
        "mode": "generate" if operation == "generation" else "edit",
        "original_sha256": sha(prompt),
        "job_id": job_id,
        "parent_id": parent_id or job_id,
        "operation": operation,
        "assets": [
            {"role": role, "sha256": sha(data), "rights": "synthetic"}
            for role, data in zip(roles, images, strict=False)
        ],
    }


def approve(
    root: Path, raw: dict[str, Any], grants: list[dict[str, Any]], **table: Any
) -> OpenAIImageSettings:
    """Write a manifest for ``raw`` below ``root`` and return the settings that pin it."""
    reviewed = OpenAIImageSettings.model_validate(raw)
    document = {
        "schema": MANIFEST_SCHEMA,
        "authorizing_decision": reviewed.window.authorizing_decision,
        "limits": {
            "destination": OFFICIAL_API_BASE,
            "profiles": [reviewed.profile_sha256],
            "grants": grants,
        }
        | table,
        "jobs": [{name: g[name] for name in ("mode", "original_sha256")} for g in grants],
    }
    data = json.dumps(document).encode()
    path = root / reviewed.window.job_manifest_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    pinned = copy.deepcopy(raw)
    pinned["window"]["job_manifest_sha256"] = sha(data)
    return OpenAIImageSettings.model_validate(pinned)


def leaves(node: Any, prefix: str = "") -> Iterator[str]:
    """Every key of the block, nested mappings and the first admitted model included."""
    for name, value in node.items():
        yield prefix + name
        if name == "admitted_models":
            yield from leaves(value[0], f"{prefix}{name}.0.")
        elif isinstance(value, dict):
            yield from leaves(value, f"{prefix}{name}.")


KEYS = tuple(leaves(EXAMPLE))


def test_example_is_disabled_and_transfers_nothing() -> None:
    settings = OpenAIImageSettings.model_validate(EXAMPLE)
    assert settings.reference_generation.enabled is False
    assert (settings.mode, settings.image_transfer_policy) == ("disabled", "forbidden")
    assert settings.model_id == "gpt-image-2.6-flare"
    assert {row.model_id for row in settings.admitted_models} == {
        "gpt-image-2.6-flare",
        "gpt-image-2.6-sunburst",
    }
    assert (settings.window.max_calls, settings.max_retries) == (30, 0)


def test_no_committed_profile_enables_the_image_api() -> None:
    declared = 0
    for path in tracked_configs(ROOT):
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        found = raw.get("openai_image") if isinstance(raw, dict) else None
        if found is not None:
            declared += 1
            assert (found["mode"], found["image_transfer_policy"]) == ("disabled", "forbidden")
    assert declared == 1


def test_block_is_optional_and_complete_in_the_runtime_profile() -> None:
    raw = vlm_profile()
    absent = RuntimeSettings.model_validate(raw)
    assert absent.openai_image is None and "openai_image" not in absent.model_dump()
    raw["openai_image"] = copy.deepcopy(EXAMPLE)
    present = RuntimeSettings.model_validate(raw)
    assert present.openai_image == OpenAIImageSettings.model_validate(EXAMPLE)
    del raw["openai_image"]["quality"]
    with pytest.raises(ValidationError, match=r"openai_image\.quality"):
        RuntimeSettings.model_validate(raw)


def test_provider_limits_gate_the_operator_caps() -> None:
    """These keys bound other values at load. Each accepts the exact fit and refuses one less."""
    raw = block()
    limits = "admitted_models.0.limits."
    encoded = data_url_characters("image/jpeg", raw["max_input_image_bytes"])
    budget = OpenAIImageSettings.model_validate(raw).peak_memory_bytes
    for key, least, message in (
        (limits + "max_prompt_characters", raw["max_prompt_chars"], "max_prompt_chars"),
        (limits + "max_images", raw["max_reference_images"] + 1, "max_reference_images"),
        (limits + "max_data_url_characters", encoded, "max_input_image_bytes"),
        ("host_memory_budget_bytes", budget, "host_memory_budget_bytes"),
    ):
        fitted = block()
        change(fitted, key, least)
        OpenAIImageSettings.model_validate(fitted)
        change(fitted, key, least - 1)
        with pytest.raises(ValidationError, match=message):
            OpenAIImageSettings.model_validate(fitted)
    change(raw, "admitted_models.0.complexity_levels", ["medium"])
    with pytest.raises(ValidationError, match="complexity must be a level"):
        OpenAIImageSettings.model_validate(raw)


def test_memory_budget_holds_the_decoded_inputs_of_every_request_in_flight() -> None:
    settings = OpenAIImageSettings.model_validate(block(max_in_flight=1))
    room = settings.host_memory_budget_bytes - settings.peak_memory_bytes
    assert settings.admits_inputs(room) and not settings.admits_inputs(room + 1)
    settings = OpenAIImageSettings.model_validate(block(max_in_flight=2))
    share = (settings.host_memory_budget_bytes - settings.peak_memory_bytes) // 2
    assert settings.admits_inputs(share) and not settings.admits_inputs(share + 1)


def test_candidate_concurrency_stays_inside_the_requests_in_flight() -> None:
    assert OpenAIImageSettings.model_validate(EXAMPLE).candidate_concurrency == 1
    fitted = block(max_in_flight=2, candidate_concurrency=2)
    assert OpenAIImageSettings.model_validate(fitted).candidate_concurrency == 2
    with pytest.raises(ValidationError, match="candidate_concurrency exceeds max_in_flight"):
        OpenAIImageSettings.model_validate(block(max_in_flight=1, candidate_concurrency=2))


@pytest.mark.parametrize("key", KEYS)
def test_openai_image_setting_missing_is_refused(key: str) -> None:
    raw = block()
    *parents, last = key.split(".")
    node: Any = raw
    for part in parents:
        node = node[int(part)] if isinstance(node, list) else node[part]
    del node[last]
    missing = (
        "declare every setting explicitly"
        if key.startswith("reference_transfer.")
        else "Field required"
    )
    with pytest.raises(ValidationError, match=missing):
        OpenAIImageSettings.model_validate(raw)


INVALID: dict[str, list[Any]] = {
    "mode": ["qualified", True],
    "qualification_evidence": [
        {"path": "runs/record.json", "sha256": "a" * 64},
        {"path": "../record.json", "sha256": "a" * 64},
        {"path": "runs/record.json", "sha256": "A"},
        "runs/record.json",
    ],
    "model_id": ["gpt-image-2.6", "gpt-image-2.5-flare", ""],
    "admitted_models": [[], [*EXAMPLE["admitted_models"], EXAMPLE["admitted_models"][0]]],
    "admitted_models.0.model_id": ["two words", ""],
    "admitted_models.0.reported_model_ids": [[], ["a", "a"]],
    "admitted_models.0.operations": [[], ["masked_edit"], ["generation", "generation"]],
    "admitted_models.0.complexity_levels": [[], ["medium"], ["extreme"]],
    "admitted_models.0.limits": [None],
    "admitted_models.0.limits.edge_multiple": [0, 4000, 48],
    "admitted_models.0.limits.max_edge": [0, 1008],
    "admitted_models.0.limits.min_pixels": [0, 1048577, 9000000],
    "admitted_models.0.limits.max_pixels": [0, 1048575],
    "admitted_models.0.limits.max_aspect_ratio": [0, 1.5],
    "admitted_models.0.limits.max_prompt_characters": [0, 31999],
    "admitted_models.0.limits.max_images": [0, 1],
    "admitted_models.0.limits.max_data_url_characters": [0, 4194304],
    "endpoint": ["https://api.openai.com", "https://api.openai.com/v1/", "http://localhost/v1"],
    "credential_ref": ["gemini_vlm", "claude", ".secrets/openai.api-key"],
    "image_transfer_policy": ["allowed", True],
    "reference_generation": [None, {}],
    "reference_generation.enabled": ["true", 1, None],
    "edit_source_orientation": ["auto", True],
    "reference_transfer": [None, {}],
    "reference_transfer.max_edge_px": [0, 3841],
    "reference_transfer.min_edge_px": [0, 1025],
    "reference_transfer.max_pixels": [0, 1048577],
    "reference_transfer.max_transfer_bytes": [0, 4194305],
    "reference_transfer.max_total_transfer_bytes": [0, 9437185],
    "reference_transfer.max_original_bytes": [0, "4"],
    "reference_transfer.max_decode_pixels": [0, 1024],
    "reference_transfer.max_total_decode_pixels": [0, 1024],
    "reference_transfer.max_aspect_error": [0.0, 1.0],
    "size": ["auto", "1024", "1000x1000", "1024X1024", "512x512", "1536x1024"],
    "edit_canvas": ["auto"],
    "max_output_pixels": [0, 1048575, 8294401],
    "quality": ["auto", "best"],
    "complexity": [None, "max"],
    "output_format": ["gif", "jpeg"],
    "background": ["clear"],
    "output_compression": [80, 101],
    "moderation": ["off"],
    "max_reference_images": [-1, 16],
    "input_formats": [[], ["image/gif"], ["image/png", "image/png"]],
    "max_prompt_chars": [0, 32001],
    "max_input_image_bytes": [0, 15728640],
    "max_input_pixels": [0, "1"],
    "max_mask_bytes": [0, 4194305, "1"],
    "max_request_bytes": [0, 4194304],
    "max_candidate_bytes": [0, 12582912],
    "max_response_bytes": [0, 8388608],
    "deadline_seconds": [0.0, 239.0, float("inf")],
    "connect_timeout_seconds": [0.0, 241.0, float("nan")],
    "request_timeout_seconds": [0.0, 9.0, 301.0],
    "max_retries": [-1, 2],
    "retry_delay_seconds": [0.0, 31.0],
    "max_retry_after_seconds": [0.0, 4.0],
    "verification_error_codes": [["Two Words"], ["a", "a"]],
    "credential_fragment_min_chars": [0, -1, "8", None],
    "max_in_flight": [0, 100],
    "max_queue": [-1, 100],
    # 3 is above the ``max_in_flight`` of the example.
    "candidate_concurrency": [0, -1, 3, 1.5, "1", True, None],
    "host_memory_budget_bytes": [0, 1048576],
    "artifact_dir": ["configs/x", "../x", "runs", "C:/x"],
    "window": [None],
    "window.authorizing_decision": ["0", "none", 1159],
    "window.arm_id": ["A", "x"],
    "window.max_calls": [0, 1, None],
    "window.max_calls_per_job": [0, 31],
    "window.job_manifest_path": ["runs/jobs.json", "configs/../x.json"],
    "window.job_manifest_sha256": ["0", "Z" * 64],
    "ledger": [None],
    "ledger.path": ["configs/x.sqlite3", "runs/../x"],
    "ledger.sqlite_driver": ["other"],
    "ledger.sqlite_minimum_version": ["new"],
    "ledger.sqlite_accepted_risk": ["", 1],
    "ledger.busy_timeout_ms": [0, 1.5],
}


@pytest.mark.parametrize("key", KEYS)
def test_openai_image_setting_refused(key: str) -> None:
    assert INVALID[key]
    for value in INVALID[key]:
        raw = block()
        change(raw, key, value)
        with pytest.raises(ValidationError):
            OpenAIImageSettings.model_validate(raw)


def test_openai_image_rejects_local_controls() -> None:
    for name in ("seed", "strength", "steps", "guidance_scale", "device", "dtype", "mask"):
        with pytest.raises(ValidationError, match="Extra inputs"):
            OpenAIImageSettings.model_validate(block() | {name: 1})


def test_model_without_complexity_needs_an_explicit_null() -> None:
    raw = block(complexity=None)
    raw["admitted_models"][0]["complexity_levels"] = []
    assert OpenAIImageSettings.model_validate(raw).complexity is None


@given(st.text(max_size=40) | st.sampled_from(["", "/", "?", "#", "@evil.test", ":443", " "]))
def test_only_the_official_destination_is_accepted(text: str) -> None:
    for value in (text, OFFICIAL_API_BASE + text, text + OFFICIAL_API_BASE):
        if value == OFFICIAL_API_BASE:
            continue
        with pytest.raises(ValidationError):
            OpenAIImageSettings.model_validate(block(endpoint=value))


@pytest.mark.parametrize(
    "value",
    [
        "https://API.openai.com/v1",
        "https://api.openai.com.evil.test/v1",
        "https://user@api.openai.com/v1",
        "https://api.openai.com:443/v1",
        "https://api.openai.com/v1?x=1",
        "https://api.\u043epenai.com/v1",
        "https://api.openai.com/v1/../v2",
    ],
)
def test_destination_lookalikes_are_refused(value: str) -> None:
    with pytest.raises(ValidationError, match="official API base"):
        OpenAIImageSettings.model_validate(block(endpoint=value))


LIMITS = ModelLimits.model_validate(EXAMPLE["admitted_models"][0]["limits"])
EDGE = st.integers(-16, 4000) | st.integers(1, 250).map(lambda n: n * 16)


@given(EDGE, EDGE)
def test_openai_image_validates_wire_geometry(width: int, height: int) -> None:
    """The documented rule, written out independently of the profile row."""
    allowed = (
        width > 0
        and height > 0
        and width % 16 == height % 16 == 0
        and max(width, height) <= 3840
        and width <= 3 * height
        and height <= 3 * width
        and 655_360 <= width * height <= 8_294_400
    )
    if allowed:
        LIMITS.check(width, height)
    else:
        with pytest.raises(ValueError, match="unsupported OpenAI image size"):
            LIMITS.check(width, height)


@given(st.integers(1, 99_999), st.integers(1, 99_999), st.text(max_size=3))
def test_size_grammar_round_trips_and_refuses_decoration(
    width: int, height: int, extra: str
) -> None:
    text = f"{width}x{height}"
    assert parse_size(text) == (width, height)
    for value in (extra + text, text + extra):
        try:
            parsed = parse_size(value)
        except ValueError:
            continue
        assert f"{parsed[0]}x{parsed[1]}" == value


@given(st.binary(max_size=200))
def test_data_url_length_is_known_before_encoding(data: bytes) -> None:
    import base64

    url = "data:image/png;base64," + base64.b64encode(data).decode()
    assert data_url_characters("image/png", len(data)) == len(url)


IMAGES = (b"source bytes", b"reference bytes")


def test_grants_are_bound_to_destination_profile_and_pin(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    jobs = [grant("one"), grant("two", "job-b", operation="reference_edit", images=IMAGES)]
    settings = approve(paths.root, block(), jobs)
    resolved = settings.resolve_grants(paths)
    assert set(resolved) == {("generate", sha("one")), ("edit", sha("two"))}
    assert [a.sha256 for a in resolved["edit", sha("two")].assets] == [sha(i) for i in IMAGES]

    unpinned = OpenAIImageSettings.model_validate(block())
    with pytest.raises(ValueError, match="pinned digest"):
        unpinned.resolve_grants(paths)
    settings = approve(paths.root, block(), jobs, destination="https://compatible.test/v1")
    with pytest.raises(ValueError, match="another destination"):
        settings.resolve_grants(paths)
    settings = approve(paths.root, block(), jobs, profiles=["1" * 64])
    with pytest.raises(ValueError, match="does not cover this profile"):
        settings.resolve_grants(paths)


def generated(**asset: Any) -> dict[str, Any]:
    item = {"role": "source", "sha256": None, "rights": "generated"} | asset
    return grant("two", "job-b", operation="global_edit", images=IMAGES[:1]) | {"assets": [item]}


def test_a_generated_source_is_named_by_right_and_never_by_digest(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    settings = approve(paths.root, block(), [grant("one"), generated() | {"parent_id": "job-a"}])
    (asset,) = settings.resolve_grants(paths)["edit", sha("two")].assets
    assert (asset.sha256, asset.rights) == (None, "generated")
    for wrong in ({"sha256": sha("x")}, {"rights": "synthetic"}, {"role": "reference"}):
        settings = approve(paths.root, block(), [generated(**wrong)])
        with pytest.raises(ValueError):
            settings.resolve_grants(paths)


def test_one_window_can_approve_both_models(tmp_path: Path) -> None:
    paths = ProjectPaths(tmp_path)
    raws = [block(), block(model_id="gpt-image-2.6-sunburst")]
    digests = [OpenAIImageSettings.model_validate(raw).profile_sha256 for raw in raws]
    assert len(set(digests)) == 2
    for raw in raws:
        assert approve(paths.root, raw, [grant("one")], profiles=digests).resolve_grants(paths)


@pytest.mark.parametrize(
    "jobs",
    [
        [grant("one"), grant("two")],
        [grant("one", parent_id="absent")],
        [
            grant("one"),
            grant("two", "job-b", parent_id="job-a"),
            grant("3", "c", parent_id="job-b"),
        ],
        [grant("one", operation="reference_edit", images=IMAGES[:1])],
        [grant("one", operation="global_edit", images=IMAGES)],
        [grant("one", operation="reference_edit", images=(*IMAGES, b"third"))],
        [grant("one") | {"mode": "edit"}],
        [
            grant("one")
            | {"assets": grant("x", operation="global_edit", images=IMAGES[:1])["assets"]}
        ],
        [
            grant("one"),
            grant("two", "job-b", parent_id="job-a"),
            grant("three", "job-c", parent_id="job-a"),
        ],
    ],
    ids=[
        "repeated-job-id",
        "unknown-parent",
        "parent-chain",
        "reference-edit-without-reference",
        "global-edit-with-reference",
        "more-references-than-profile",
        "mode-operation-mismatch",
        "generation-with-image",
        "family-above-job-cap",
    ],
)
def test_incoherent_grants_are_refused(tmp_path: Path, jobs: list[dict[str, Any]]) -> None:
    paths = ProjectPaths(tmp_path)
    settings = approve(paths.root, block(), jobs)
    with pytest.raises(ValueError):
        settings.resolve_grants(paths)
