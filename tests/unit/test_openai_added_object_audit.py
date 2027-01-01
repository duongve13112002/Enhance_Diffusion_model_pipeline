"""The OpenAI audit of an added object: pictures, spend, cancellation and refusals (R-261, R-267).

The replies are the stored X01 shapes the other providers are tested on. The transport is a
labelled double. The decisions all providers share are tested in ``test_free_region_votes``.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager
from dataclasses import replace
from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from image_correction import openai_vlm_ledger
from image_correction.audit_plan import Recommendation, RegionKind
from image_correction.audit_receipt import AUDIT_UNSUPPORTED, AuditExecutionReceiptV2
from image_correction.audit_service import AuditExecutionError, AuditInvocation
from image_correction.config import RuntimeSettings
from image_correction.contracts import ImageSize
from image_correction.observation_audit import PlacementCode
from image_correction.openai_audit_enhancement import AuditCodec
from image_correction.openai_vlm_provider import OpenAIVlmProvider
from image_correction.user_supplied_references import USER_REFERENCE_CLOUD_DIGESTS_KEY
from tests.support.count_model_context import explicit_count_models  # noqa: F401
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import test_cloud_audit_features as cloud
from tests.unit import test_missing_object_placement as placement
from tests.unit.audit_provider_rig import (
    audit_ledger_row_count,
    claude_audit,
    cloud_invocation,
    gemini_audit,
)
from tests.unit.openai_audit_rig import openai_audit
from tests.unit.test_cloud_audit_lifecycle import before_call
from tests.unit.test_cloud_audit_service import ALL_MET
from tests.unit.test_free_region_votes import added_object_case
from tests.unit.test_observation_audit import ScriptedTransport, observations
from tests.unit.test_observation_audit import ledger as trusted_ledger
from tests.unit.test_openai_audit_enhancement import user_parts
from tests.unit.test_rotated_picture_checks import (
    UNTURNABLE,
    SpyLoader,
    displayed_size,
    unturnable,
)

pytestmark = [
    pytest.mark.usefixtures("no_network"),
    pytest.mark.usefixtures("explicit_count_models"),
]


def shown(body: dict[str, Any], *, chat: bool = False) -> list[tuple[str, bytes]]:
    """Every picture of one request body with the label that precedes it."""
    parts = user_parts(body, chat=chat)
    assert isinstance(parts, list)
    pictures = []
    for label, part in pairwise(parts):
        if "image_url" in part:
            url = part["image_url"]["url"] if chat else part["image_url"]
            pictures.append((label["text"], base64.b64decode(url.split(",", 1)[1])))
    return pictures


@pytest.mark.parametrize("chat", [False, True])
def test_every_picture_is_sent_recorded_and_counted(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, chat: bool
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=1, x01="none")
    audit = openai_audit(project_tmp, replies, invoked, monkeypatch, chat=chat, placement=limits)
    execution = audit.service.audit(invoked)
    assert execution.placement_proposal is not None

    both = [
        (item.manifest.label, Path(item.path).read_bytes()) for item in invoked.comparison_images
    ]
    assert len(both) == 2
    # A placement judges the empty area, so it sees SOURCE alone.
    sent = [shown(body, chat=chat) for body in audit.sdk_calls()]
    assert sent == [both, both, both[:1]]

    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    assert [call.stage for call in receipt.calls] == ["observations", "edit_proposals", "placement"]
    assert [
        [(item.label, item.original_bytes) for item in call.image_transfers or ()]
        for call in receipt.calls
    ] == [[(label, len(data)) for label, data in pictures] for pictures in sent]
    assert audit.ledger_rows() == [("audit", "settled")] * 3


def test_a_scaled_picture_is_sent_and_the_receipt_binds_both_versions(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grant names the original picture. The receipt also names the copy that was sent."""
    invoked, replies, limits = added_object_case(project_tmp, samples=1, x01="none")
    bound = {"max_edge_px": 24, "min_edge_px": 16, "max_aspect_error": 0.05}
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, image_transfer=bound, placement=limits
    )
    execution = audit.service.audit(invoked)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    originals = [item.manifest.sha256 for item in invoked.comparison_images]
    for call, body in zip(receipt.calls, audit.sdk_calls(), strict=True):
        sent = [data for _, data in shown(body)]
        records = call.image_transfers or ()
        assert [item.original_sha256 for item in records] == originals[: len(sent)]
        assert [item.transfer_sha256 for item in records] == [
            hashlib.sha256(data).hexdigest() for data in sent
        ]
        assert [max(item.transfer_width, item.transfer_height) for item in records] == [
            min(bound["max_edge_px"], max(item.original_width, item.original_height))
            for item in records
        ]
        assert records[0].transfer_sha256 != records[0].original_sha256
    cloud.verify(audit, invoked, execution)


def _tagged_source(root: Path, orientation: int, declared: tuple[int, int]) -> AuditInvocation:
    """An audit of a 64x32 file with an EXIF tag whose manifest declares ``declared``."""
    invoked = replace(
        cloud_invocation(root), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    exif = Image.Exif()
    exif[274] = orientation
    with Image.new("RGB", (64, 32), "red") as picture, io.BytesIO() as output:
        picture.save(output, format="PNG", exif=exif)
        return _with_source(invoked, output.getvalue(), declared)


def _with_source(
    invoked: AuditInvocation, data: bytes, declared: tuple[int, int]
) -> AuditInvocation:
    Path(invoked.source_image.path).write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    width, height = declared
    manifest = replace(invoked.source_image.manifest, sha256=digest, width=width, height=height)
    return replace(
        invoked,
        source_image=replace(invoked.source_image, manifest=manifest),
        request=invoked.request.model_copy(
            update={"source_sha256": digest, "source_size": ImageSize(width=width, height=height)}
        ),
    )


@pytest.mark.parametrize("provider", ["openai", "gemini", "claude"])
@pytest.mark.parametrize("orientation", range(1, 9))
def test_a_rotated_source_is_audited_upright(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, orientation: int
) -> None:
    """The manifest declares the displayed size, which an EXIF tag of 5 to 8 swaps."""
    displayed = (32, 64) if orientation in {5, 6, 7, 8} else (64, 32)
    invoked = _tagged_source(project_tmp, orientation, displayed)
    replies = [json.dumps(observations(*ALL_MET))]
    audit = _lane_audit(provider, project_tmp, replies, invoked, monkeypatch)
    execution = audit.service.audit(invoked)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    (body,) = audit.sdk_calls()
    if provider == "openai":
        ((_, sent),) = shown(body)
    elif provider == "claude":
        (sent,) = [
            base64.b64decode(block["source"]["data"])
            for block in body["messages"][0]["content"]
            if block["type"] == "image"
        ]
    else:
        (sent,) = [
            part.inline_data.data for part in body["contents"].parts if part.inline_data is not None
        ]
    with Image.open(io.BytesIO(sent)) as opened:
        assert opened.size == displayed and opened.getexif().get(274, 1) == 1
    (record,) = [item for call in receipt.calls for item in call.image_transfers or ()]
    assert record.original_sha256 == invoked.source_image.manifest.sha256
    assert record.transfer_sha256 == hashlib.sha256(sent).hexdigest()
    assert (record.original_width, record.original_height) == displayed
    assert (record.transfer_width, record.transfer_height) == displayed
    cloud.verify(audit, invoked, execution)


def _lane_audit(
    provider: str,
    root: Path,
    replies: list[str],
    invoked: AuditInvocation,
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    if provider == "openai":
        return openai_audit(root, replies, invoked, monkeypatch)
    if provider == "gemini":
        return gemini_audit(root, replies, invoked=invoked)
    return claude_audit(root, replies)


@pytest.mark.parametrize("provider", ["openai", "gemini", "claude"])
@pytest.mark.parametrize(("orientation", "declared"), [(6, (64, 32)), (1, (32, 64)), (3, (32, 64))])
def test_a_source_whose_manifest_is_not_its_displayed_size_is_never_sent(
    project_tmp: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    orientation: int,
    declared: tuple[int, int],
) -> None:
    invoked = _tagged_source(project_tmp, orientation, declared)
    audit = _lane_audit(provider, project_tmp, [], invoked, monkeypatch)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_image_unreadable"
    assert audit.sdk_calls() == [] and audit.ledger_rows() == []


@pytest.mark.parametrize("provider", ["openai", "gemini", "claude"])
@pytest.mark.parametrize("kind", UNTURNABLE)
def test_a_source_that_cannot_be_turned_is_refused_before_key_and_spend(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, kind: str
) -> None:
    invoked = replace(
        cloud_invocation(project_tmp), trusted_requirement_ledger=trusted_ledger(tagged=True)
    )
    invoked = _with_source(invoked, unturnable(kind)[0], displayed_size(6))
    audit = _lane_audit(provider, project_tmp, ["never sent"], invoked, monkeypatch)
    with pytest.raises(AuditExecutionError):
        audit.service.audit(invoked)
    assert audit.sdk_calls() == [] and audit.ledger_rows() == []
    if provider == "gemini":
        assert SpyLoader.reads == audit.rig.builds == []
    elif provider == "claude":
        assert not audit.extra["factory"].calls


@pytest.mark.parametrize("max_images", [2, 3])
def test_the_picture_limit_of_the_profile_decides_how_many_references_travel(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, max_images: int
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=2, x01="none")
    assert len(invoked.comparison_images) == 3
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, max_images=max_images, placement=limits
    )
    if max_images == 3:
        audit.service.audit(invoked)
        assert [len(shown(body)) for body in audit.sdk_calls()] == [3, 3, 1]
        return
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_setup_refused"
    assert audit.sdk_calls() == []


def test_an_editor_placed_object_needs_no_placement_call(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked = cloud.cat_invocation(project_tmp, cloud.approved(max_extra_vlm_calls=1))
    audit = openai_audit(
        project_tmp, cloud._scripted_cat_calls(), invoked, monkeypatch, editor_placed=True
    )
    execution = audit.service.audit(invoked)
    assert [region.kind for region in execution.plan.regions] == [RegionKind.EDITOR_PLACED]
    assert [edit.operation.value for edit in execution.plan.edits] == ["add"]
    assert audit_ledger_row_count(audit) == len(audit.sdk_calls()) == 2
    assert cloud.verify(audit, invoked, execution).stages == ("observations", "edit_proposals")


def test_the_audit_allowance_of_the_profile_refuses_the_placement_before_it_is_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    # The load refuses this allowance when the profile places boxes. A plan can still need more
    # calls than the load can know, so the ledger must refuse on its own.
    monkeypatch.setattr(RuntimeSettings, "audit_places_boxes", False)
    # The allowance counts calls. A retry of the same call is not a second one.
    audit = openai_audit(
        project_tmp, [429, *replies], invoked, monkeypatch, audit_calls=2, placement=limits
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_budget_exhausted"
    assert len(audit.sdk_calls()) == len(audit.ledger_rows()) == 3


@pytest.mark.parametrize("window", [1, 2])
def test_a_used_up_window_refuses_before_the_next_send(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, window: int
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    admission = openai_vlm_ledger.Admission

    def smaller(decision: str, arm: str, _ceiling: int, *pins: str) -> Any:
        return admission(decision, arm, window, *pins)

    # The profile check wants room for every role, so only the ledger sees the small window.
    monkeypatch.setattr(openai_vlm_ledger, "Admission", smaller)
    audit = openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "audit_budget_exhausted"
    assert len(audit.sdk_calls()) == len(audit.ledger_rows()) == window


@pytest.mark.parametrize("number", [1, 2, 3])
def test_a_cancelled_job_sends_nothing_more(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, number: int
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    audit = openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
    before_call(audit, number, lambda: audit.service.cancel(invoked.request.request_id))
    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)
    assert stopped.value.code == "audit_cancelled"
    assert len(audit.sdk_calls()) == number - 1


def test_a_cancel_during_a_call_sends_no_retry(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")

    def cancelled(_body: dict[str, Any]) -> int:
        audit.service.cancel(invoked.request.request_id)
        return 429

    audit = openai_audit(project_tmp, [cancelled, *replies], invoked, monkeypatch, placement=limits)
    with pytest.raises(AuditExecutionError) as stopped:
        audit.service.audit(invoked)
    assert stopped.value.code == "audit_cancelled"
    assert len(audit.sdk_calls()) == 1


@pytest.mark.parametrize("grant", ["missing", "reversed", "other", "no_consent"])
def test_pictures_outside_the_grant_or_the_consent_never_travel(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, grant: str
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=1, x01="none")
    source, sample = granted = invoked.comparison_images
    if grant == "missing":
        granted = (source,)
    elif grant == "reversed":
        granted = (sample, source)
    elif grant == "other":
        granted = (source, source)
    else:
        metadata = dict(invoked.request.upstream_metadata)
        del metadata[USER_REFERENCE_CLOUD_DIGESTS_KEY]
        invoked = replace(
            invoked, request=invoked.request.model_copy(update={"upstream_metadata": metadata})
        )
    audit = openai_audit(
        project_tmp, replies, invoked, monkeypatch, granted=granted, placement=limits
    )
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    if grant != "no_consent":
        assert refused.value.code == "audit_image_manifest_mismatch"
    assert audit.sdk_calls() == []


def _anchor(reply: dict[str, Any]) -> dict[str, Any]:
    return next(item for item in reply.values() if "anchor_observation" in item)


def _no_witness(reply: dict[str, Any]) -> str:
    del _anchor(reply)["anchor_observation"]
    return json.dumps(reply)


def _foreign_witness(reply: dict[str, Any]) -> str:
    row = next(item for item in reply.values() if "anchor_observation" not in item)
    row["anchor_observation"] = _anchor(reply)["anchor_observation"]
    return json.dumps(reply)


def _doubled_witness(reply: dict[str, Any]) -> str:
    witness = f'"anchor_observation": {json.dumps(_anchor(reply)["anchor_observation"])}'
    text = json.dumps(reply)
    assert text.count(witness) == 1
    return text.replace(witness, f"{witness}, {witness}")


@pytest.mark.parametrize("change", [_no_witness, _foreign_witness, _doubled_witness])
def test_a_missing_or_duplicate_witness_ends_the_audit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: Callable[[dict[str, Any]], str]
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    raw = change(json.loads(replies[0]))
    audit = openai_audit(project_tmp, [raw, *replies[1:]], invoked, monkeypatch, placement=limits)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "response_validation_failed"
    assert len(audit.sdk_calls()) == 1


def _without_anchor(text: str) -> str:
    reply = json.loads(text)
    del reply["anchor"]
    return json.dumps(reply)


def _refused_replies() -> dict[str, Callable[[str], str]]:
    """Ways a placement reply can be malformed, by case name."""
    return {
        "no_anchor": _without_anchor,
        "extra_key": lambda text: json.dumps(json.loads(text) | {"note": "x"}),
        "not_json": lambda text: text[:-1],
        "not_an_object": lambda text: f"[{text}]",
    }


@pytest.mark.parametrize(
    ("samples", "defect"),
    [*((0, name) for name in _refused_replies()), (1, "no_anchor"), (1, "not_json")],
)
@pytest.mark.parametrize("provider", ["local", "claude", "gemini", "openai"])
def test_a_refused_placement_reply_leaves_the_object_in_review_on_every_provider(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, provider: str, samples: int, defect: str
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=samples, x01="none")
    limits = replace(limits, max_schema_repairs=0)
    replies = [*replies[:2], _refused_replies()[defect](replies[2])]
    calls: Callable[[], int]
    if provider == "local":
        transport = ScriptedTransport(replies)
        service = placement._service(project_tmp, transport, limits)
        calls = lambda: len(transport.calls)  # noqa: E731
    else:
        audit = (
            openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
            if provider == "openai"
            else cloud.build(provider, project_tmp, invoked, replies, placement=limits)
        )
        service = audit.service
        calls = lambda: len(audit.sdk_calls())  # noqa: E731
    execution = service.audit(invoked)
    assert calls() == 3
    assert execution.placement_proposal is None
    assert execution.plan.recommendation is Recommendation.REVIEW
    assert execution.review_reason_codes == (PlacementCode.RESPONSE_INVALID.value,)
    assert len(execution.raw_response_artifacts) == 3
    if provider == "claude":
        receipt = execution.audit_receipt
        assert isinstance(receipt, AuditExecutionReceiptV2)
        cloud.verify(audit, invoked, execution)
        with closing(sqlite3.connect(audit.extra["ledger"]._path)) as connection:
            call_id, request_sha256, state = connection.execute(
                "SELECT call_id, request_sha256, state FROM claude_call_reservations ORDER BY rowid"
            ).fetchall()[2]
        placement_call = receipt.calls[2]
        assert state == "succeeded"
        assert placement_call.call_id_sha256 == hashlib.sha256(call_id.encode()).hexdigest()
        assert placement_call.request_sha256 == request_sha256
        assert placement_call.response_sha256 == hashlib.sha256(replies[2].encode()).hexdigest()
        if samples:
            transfers = placement_call.image_transfers
            assert transfers is not None
            assert [(item.label, item.original_sha256) for item in transfers] == [
                ("SOURCE", invoked.source_image.manifest.sha256)
            ]


@pytest.mark.parametrize("samples", [0, 1])
def test_the_receipt_names_the_attempt_that_gave_the_refused_reply(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, samples: int
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=samples, x01="none")
    audit = openai_audit(
        project_tmp,
        [*replies[:2], 429, _without_anchor(replies[2])],
        invoked,
        monkeypatch,
        placement=limits,
    )
    execution = audit.service.audit(invoked)
    receipt = execution.audit_receipt
    assert isinstance(receipt, AuditExecutionReceiptV2)
    cloud.verify(audit, invoked, execution)
    assert [call.stage for call in receipt.calls] == ["observations", "edit_proposals", "placement"]
    refused = receipt.calls[2]
    assert [item.label for item in refused.image_transfers or ()] == ["SOURCE"]
    # Two attempts were sent for the placement. The receipt binds the one that answered.
    assert len(audit.sdk_calls()) == 4
    block = audit.extra["resolved"].settings.openai_vlm
    with closing(sqlite3.connect(project_tmp / block.ledger.path)) as connection:
        rows = connection.execute(
            "SELECT call_id, request_sha256 FROM openai_attempts ORDER BY rowid"
        ).fetchall()
    attempts = [(hashlib.sha256(row[0].encode()).hexdigest(), row[1]) for row in rows]
    assert len(attempts) == 4
    assert (refused.call_id_sha256, refused.request_sha256) == attempts[3]


@pytest.mark.parametrize("fault", ["no_record", "other_picture", "not_settled"])
def test_a_refused_placement_without_proof_of_its_pictures_ends_the_audit(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, x01="none")
    last = replies[2] if fault == "not_settled" else _without_anchor(replies[2])
    audit = openai_audit(project_tmp, [*replies[:2], last], invoked, monkeypatch, placement=limits)
    complete = OpenAIVlmProvider.complete
    settle = openai_vlm_ledger.OpenAILedger.settle
    settled: list[object] = []

    async def changed(self: OpenAIVlmProvider, request: Any, *args: Any, **kwargs: Any) -> Any:
        try:
            return await complete(self, request, *args, **kwargs)
        finally:
            if request.kind == "placement" and fault != "not_settled":
                record = kwargs["seen"].image_transfers
                assert len(record) == 1
                kwargs["seen"].image_transfers = (
                    () if fault == "no_record" else (dict(record[0]) | {"receipt": "0" * 64},)
                )

    def refuses(self: Any, *args: Any) -> Any:
        settled.append(None)
        if fault == "not_settled" and len(settled) == 3:
            raise openai_vlm_ledger.LedgerError()
        return settle(self, *args)

    monkeypatch.setattr(OpenAIVlmProvider, "complete", changed)
    monkeypatch.setattr(openai_vlm_ledger.OpenAILedger, "settle", refuses)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    assert refused.value.code == "response_validation_failed"
    assert len(audit.sdk_calls()) == len(audit.ledger_rows()) == 3


def test_the_codec_binds_every_picture_and_its_order(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=1, x01="none")
    audit = openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
    codec = AuditCodec.__call__
    seen: list[tuple[AuditCodec, Any, Any]] = []

    def recorded(self: AuditCodec, request: Any, admission: Any) -> Any:
        seen.append((self, request, admission))
        return codec(self, request, admission)

    monkeypatch.setattr(AuditCodec, "__call__", recorded)
    audit.service.audit(invoked)
    by_stage = {request.kind: (owner, request, admission) for owner, request, admission in seen}
    owner, observation, admission = by_stage["observations"]
    source, sample = observation.images
    placement_owner, placement, placement_admission = by_stage["placement"]
    render = observation.render

    refused = [
        (owner, replace(observation, images=images), admission)
        for images in (
            (source,),
            (sample, source),
            (source, sample, sample),
            (source, replace(sample, data=source.data)),
            (source, replace(sample, label="REFERENCE:other")),
        )
    ]
    # The rendered roster and the pictures agree here, but the text names another roster.
    refused += [
        (
            owner,
            replace(
                observation, images=(source,), render=replace(render, images=render.images[:1])
            ),
            admission,
        ),
        (
            placement_owner,
            replace(
                placement,
                images=(source, sample),
                render=replace(placement.render, images=render.images),
            ),
            placement_admission,
        ),
    ]
    codec(owner, observation, admission)
    codec(placement_owner, placement, placement_admission)
    for owner_, request, admitted in refused:
        with pytest.raises(ValueError, match=AUDIT_UNSUPPORTED):
            codec(owner_, request, admitted)


@pytest.mark.parametrize("change", ["placement_first", "reference_in_placement", "other_prompt"])
def test_a_placement_needs_the_accepted_audit_and_source_alone(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    invoked, replies, limits = added_object_case(project_tmp, samples=1, x01="none")
    audit = openai_audit(project_tmp, replies, invoked, monkeypatch, placement=limits)
    captured: list[dict[str, Any]] = []
    original = audit.service._client_context

    class Recorder:
        """Passes the audit through, then replays its placement call in a changed form."""

        def __init__(self, client: Any) -> None:
            self._client = client

        def __getattr__(self, name: str) -> Any:
            return getattr(self._client, name)

        def request_validated(self, **kwargs: Any) -> Any:
            captured.append(kwargs)
            if not captured[2:]:
                return self._client.request_validated(**kwargs)
            changed = dict(kwargs)
            if change == "placement_first":
                self._client._accepted = None
            elif change == "reference_in_placement":
                changed["images"] = captured[0]["images"]
                changed["prompt"] = replace(kwargs["prompt"], images=captured[0]["prompt"].images)
            else:
                changed["original_prompt_sha256"] = "0" * 64
            return self._client.request_validated(**changed)

    @contextmanager
    def recorded() -> Iterator[Any]:
        with original() as client:
            yield Recorder(client)

    monkeypatch.setattr(audit.service, "_client_context", recorded)
    with pytest.raises(AuditExecutionError) as refused:
        audit.service.audit(invoked)
    # The shared consent check meets a reference that this placement never declared first.
    undeclared = change == "reference_in_placement"
    assert refused.value.code == (
        "user_references_cloud_not_allowed" if undeclared else AUDIT_UNSUPPORTED
    )
    assert len(audit.sdk_calls()) == 2
