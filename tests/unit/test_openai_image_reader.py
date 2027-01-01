"""The second reader of image numbers on OpenAI (decisions 589, 1210, 1214; R-261, R-267).

The HTTP transport and reader 1's numbers are labelled doubles. The runtime composition, the
generation stage, the SDK serializers, the job manifest and the SQLite ledger are real. Nothing
here is live evidence.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings, load_profile_yaml
from image_correction.generation_pipeline import StageReviewError
from image_correction.image_references import (
    IMAGE_READER_DEADLINE,
    IMAGE_READER_FAILED,
    IMAGE_READER_MISMATCH,
    IMAGE_READER_UNKNOWN,
    run_image_reader,
)
from image_correction.openai_vlm_settings import OpenAIVlmSettings
from image_correction.profile_overlay import merge_overlay
from image_correction.reader_judges import bound_reader_request_policy
from image_correction.secrets import SecretLoader
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.test_generation_input_edit_qa1 import numbered_context, numbered_reader
from tests.unit.test_openai_audit_enhancement import profile as vision_profile
from tests.unit.test_openai_reader_provider import (
    OFFLINE_CALL_TIMEOUT,
    ledger_for,
    reader_profile,
    resolve,
)
from tests.unit.test_openai_reference_profiles import VISION_OVERLAY
from tests.unit.test_openai_requirement_provider import _output, _runtime
from tests.unit.test_openai_vlm import DUMMY, mock_sdk

pytestmark = pytest.mark.usefixtures("no_network")
ROLE = "image_reader"
ROLES = ("edit_planner", ROLE)


@pytest.fixture(autouse=True)
def credential_double(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SecretLoader, "load", lambda *_: SimpleNamespace(value=DUMMY))


def image_profile(wire: str = "responses", **reader: Any) -> dict[str, Any]:
    """Only the image reader on OpenAI: the two other readers are off."""
    raw = reader_profile(wire)
    fields = raw["requirement_planner"]["language_fields"]
    for name in ("reviewed_second_reader", "model_text_reader"):
        fields[name]["mode"] = "off"
        fields[name].update(provider_id="local", role="audit")
        del raw["vlm_role_backends"][name]
    del fields["reviewed_second_reader"]["max_calls_per_job"]
    fields[ROLE].update(
        {
            "mode": "judge",
            "provider_id": "openai",
            "role": ROLE,
            "timeout_seconds": OFFLINE_CALL_TIMEOUT,
            "max_calls": 1,
            "max_unbound_rereads": 1,
        }
        | reader
    )
    raw["vlm_role_backends"][ROLE] = "luna"
    calls = fields[ROLE]["max_calls"] + fields[ROLE]["max_unbound_rereads"]
    raw["openai_vlm"]["window"].update(
        role_limits={"edit_planner": 6, ROLE: 2 * calls}, max_calls_per_job=40
    )
    return raw


def deployed(root: Path, raw: dict[str, Any], text: str, **options: Any) -> ResolvedRuntimeSettings:
    options.setdefault("roles", ROLES)
    return resolve(root, raw, edit_prompt=text, generate_prompt=text, **options)


def answer(
    affirmed: tuple[int, ...] = (), *, unknown: tuple[int, ...] = (), chat: bool = False, **row: Any
) -> Callable[[dict[str, Any]], dict[str, Any]]:
    def reply(body: dict[str, Any]) -> dict[str, Any]:
        asked = json.loads(body["messages"][-1]["content"] if chat else body["input"])
        (field,) = asked["fields"]
        verdicts = {
            index: "unknown" if index in unknown else "affirmed" if index in affirmed else "absent"
            for index in field["image_indexes"]
        }
        content = json.dumps(
            {
                "request_sha256": asked["request_sha256"],
                "binding_sha256": asked["binding_sha256"],
                "fields": [
                    {
                        "field_id": "F1",
                        "presence": "unknown" if unknown else "present" if affirmed else "absent",
                        "outside_roster": False,
                        "indexes": [
                            {"index": index, "verdict": verdict}
                            for index, verdict in verdicts.items()
                        ],
                    }
                    | row
                ],
            }
        )
        return {"answer": {"content": content}} if chat else _output(content)

    return reply


async def read(
    profile: ResolvedRuntimeSettings, monkeypatch: pytest.MonkeyPatch, ctx: Any, ledger: Any
) -> dict[str, Any]:
    """Through the generation stage with the composed reader, as a job runs it."""
    composed = _runtime(profile, monkeypatch)
    try:
        planner = profile.settings.requirement_planner
        assert planner is not None
        built, _ = numbered_reader(1)
        built._planner_settings = built._planner_settings.model_copy(
            update={
                "language_fields": built._planner_settings.language_fields.model_copy(
                    update={ROLE: planner.language_fields.image_reader}
                )
            }
        )
        built._image_reader = composed.image_reader
        built._image_reader_identity = composed.image_reader_identity
        evidence = await built._read_image_numbers(ctx, ledger)
        assert evidence is not None
        return evidence
    finally:
        composed.close()


def case(number: int = 2, *, source: bool = True, references: int = 2) -> tuple[Any, Any, str]:
    ctx, ledger = numbered_context(number, source=source, references=references)
    consented = replace(ctx, submission=replace(ctx.submission, allow_cloud=True))
    return consented, ledger, consented.submission.prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("wire", ["responses", "chat_completions"])
@pytest.mark.parametrize(
    ("source", "references", "number"), [(True, 2, 2), (True, 2, 3), (False, 2, 2)]
)
async def test_a_bound_second_or_third_image_is_confirmed_under_its_own_flow(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    wire: str,
    source: bool,
    references: int,
    number: int,
) -> None:
    ctx, ledger, text = case(number, source=source, references=references)
    # Only the job's own flow grants the role, so a call under the other one would be refused.
    without = ("edit_planner",)
    profile = deployed(
        tmp_path,
        image_profile(wire),
        text,
        roles=ROLES if source else without,
        generate_roles=without if source else ROLES,
    )
    chat = wire == "chat_completions"
    calls = mock_sdk(monkeypatch, [answer((number,), chat=chat)], chat=chat)
    evidence = await read(profile, monkeypatch, ctx, ledger)
    assert evidence["stated"] == evidence["confirmed"] == [number]
    assert evidence["review"] is None and evidence["calls"] == len(calls) == 1
    assert evidence["reader"]["provider_id"] == "openai"
    user = calls[0]["messages"][-1]["content"] if chat else calls[0]["input"]
    asked = json.loads(user)
    # Text only, and reader 1's number is never told to reader 2.
    assert [field["text"] for field in asked["fields"]] == [text]
    assert asked["fields"][0]["image_indexes"] == list(range(1, source + references + 1))
    assert "stated" not in user


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "review"),
    [
        (answer((3,)), IMAGE_READER_MISMATCH),
        (answer(()), IMAGE_READER_MISMATCH),
        (answer((2,), unknown=(1,)), IMAGE_READER_UNKNOWN),
        (answer((2,), outside_roster=True), IMAGE_READER_FAILED),
        (answer((2,), field_id="F2"), IMAGE_READER_FAILED),
    ],
    ids=["other-number", "no-number", "unknown", "outside-roster", "foreign-field"],
)
async def test_a_disagreeing_or_unbound_answer_stops_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reply: Any, review: str
) -> None:
    ctx, ledger, text = case()
    profile = deployed(tmp_path, image_profile(max_unbound_rereads=0), text)
    calls = mock_sdk(monkeypatch, [reply])
    with pytest.raises(StageReviewError, match=review):
        await read(profile, monkeypatch, ctx, ledger)
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(("rereads", "passes"), [(0, False), (1, False), (2, True)])
async def test_the_reread_setting_bounds_the_calls_after_an_unbound_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rereads: int, passes: bool
) -> None:
    ctx, ledger, text = case()
    profile = deployed(tmp_path, image_profile(max_unbound_rereads=rereads), text)
    unbound = answer((2,), outside_roster=True)
    calls = mock_sdk(monkeypatch, [unbound, unbound, answer((2,))])
    if passes:
        assert (await read(profile, monkeypatch, ctx, ledger))["calls"] == 3
    else:
        with pytest.raises(StageReviewError, match=IMAGE_READER_FAILED):
            await read(profile, monkeypatch, ctx, ledger)
    assert len(calls) == 1 + rereads
    assert ledger_for(profile, ROLE).capacity().remaining_calls == 500 - len(calls)


@pytest.mark.asyncio
async def test_a_self_contradictory_answer_is_refused_without_a_reread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx, ledger, text = case()
    profile = deployed(tmp_path, image_profile(max_unbound_rereads=2), text)
    calls = mock_sdk(monkeypatch, [answer((2,), presence="absent")])
    with pytest.raises(StageReviewError, match=IMAGE_READER_FAILED):
        await read(profile, monkeypatch, ctx, ledger)
    assert len(calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("gap", ["no-grant", "no-consent", "other-prompt"])
async def test_a_call_outside_its_grant_is_never_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, gap: str
) -> None:
    ctx, ledger, text = case()
    if gap == "no-consent":
        ctx = replace(ctx, submission=replace(ctx.submission, allow_cloud=False))
    roles = {"roles": ("edit_planner",), "generate_roles": ROLES} if gap == "no-grant" else {}
    granted = "Another request." if gap == "other-prompt" else text
    profile = deployed(tmp_path, image_profile(), granted, **roles)
    calls = mock_sdk(monkeypatch, [])
    with pytest.raises(StageReviewError, match=IMAGE_READER_FAILED):
        await read(profile, monkeypatch, ctx, ledger)
    assert not calls and ledger_for(profile, ROLE).capacity().remaining_calls == 500


def test_the_same_author_is_refused_when_the_profile_wants_another_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, _, text = case()
    raw = image_profile(require_different_model=True)
    with pytest.raises(ValueError, match="require_different_model"):
        _runtime(deployed(tmp_path, raw, text), monkeypatch)


def test_a_used_up_deadline_sends_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, ledger, text = case()
    profile = deployed(tmp_path, image_profile(), text)
    composed = _runtime(profile, monkeypatch)
    calls = mock_sdk(monkeypatch, [])
    planner = profile.settings.requirement_planner
    assert planner is not None
    try:
        with bound_reader_request_policy(True):
            reading = run_image_reader(
                composed.image_reader,
                ledger=ledger,
                request_text=text,
                settings=planner.language_fields.image_reader,
                attached_images=1,
                reader_identity=composed.image_reader_identity,
                reference_roster=("a" * 64,),
                max_envelope_bytes=planner.max_response_bytes,
                owner_run_id="deadline-job",
                remaining_seconds=lambda: 0.0,
            )
    finally:
        composed.close()
    assert reading.review == IMAGE_READER_DEADLINE and not calls


# --- settings ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "path",
    [
        *(
            ("requirement_planner", "language_fields", ROLE, key)
            for key in ("max_calls", "max_unbound_rereads", "timeout_seconds", "role")
        ),
        ("requirement_planner", "language_fields", ROLE, "require_different_model"),
        ("openai_vlm", "window", "role_limits", ROLE),
        ("vlm_role_backends", ROLE),
    ],
)
def test_each_required_key_is_refused_when_absent(path: tuple[str, ...]) -> None:
    raw = image_profile()
    RuntimeSettings.model_validate(raw)
    changed = copy.deepcopy(raw)
    node = changed
    for name in path[:-1]:
        node = node[name]
    del node[path[-1]]
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(changed)


@pytest.mark.parametrize("offset", [-1, 1])
def test_the_role_allowance_equals_both_linked_flows(offset: int) -> None:
    raw = image_profile(max_calls=2, max_unbound_rereads=1)
    assert raw["openai_vlm"]["window"]["role_limits"][ROLE] == 6
    RuntimeSettings.model_validate(raw)
    raw["openai_vlm"]["window"]["role_limits"][ROLE] += offset
    with pytest.raises(ValidationError, match="reader role cap must match the two linked legs"):
        RuntimeSettings.model_validate(raw)


def test_the_role_has_no_picture_slot(tmp_path: Path) -> None:
    from image_correction.openai_vlm_settings import JobGrant

    with pytest.raises(ValidationError, match="cannot transfer that many images"):
        JobGrant.model_validate(
            {
                "mode": "edit",
                "original_sha256": "1" * 64,
                "roles": [ROLE],
                "parent": None,
                "transfers": [{"role": ROLE, "receipts": ["2" * 64]}],
            }
        )


def test_the_commented_example_block_selects_the_openai_image_reader() -> None:
    text = VISION_OVERLAY.read_text(encoding="utf-8")
    commented = text.split("# image-reader-block-begin\n")[1].split("# image-reader-block-end\n")[0]
    overlay = "".join(line.removeprefix("# ") for line in commented.splitlines(keepends=True))
    raw = vision_profile()
    merge_overlay(raw, load_profile_yaml(overlay))
    settings = RuntimeSettings.model_validate(raw)
    assert settings.requirement_planner is not None
    reader = settings.requirement_planner.language_fields.image_reader
    assert (reader.mode, reader.provider_id, reader.role) == ("judge", "openai", ROLE)
    assert isinstance(settings.openai_vlm, OpenAIVlmSettings)
    assert settings.openai_vlm.window.role_limits[ROLE] == 2 * reader.max_total_calls
