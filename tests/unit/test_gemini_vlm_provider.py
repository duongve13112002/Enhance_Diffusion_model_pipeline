"""R3-VLMN-R3 A2: the Gemini VLM provider (decisions 450, 454, 456, 457, 475).

Labelled doubles only: a fake SDK client, a real ledger file below the project-local temp root and
an owned dummy key file. No network, no real key and no paid call. Each group names the bug class
it closes: admission and ordering (no key read, client or row before a refusal), request shape (what
reaches the wire), secrets (the key never leaves the SDK argument), the failure matrix (closed
reason code, ledger state and count), identity (byte-equal ``model_version`` only), settlement from
usage, a cancel or a crash after the dispatch, and concurrency.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import random
import sqlite3
import threading
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, ClassVar

import httpx
import pytest
from google.genai import errors as genai_errors
from google.genai import types
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image

from image_correction import gemini_vlm_provider as provider_module
from image_correction.b3_cluster_smoke import restrict_file_permissions
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_provider import (
    CLIENT_UNAVAILABLE,
    FAILURE_CLASSES,
    GEMINI_API_ORIGIN,
    GEMINI_VLM_RUNTIME_REVISION,
    IMAGE_UNFIT,
    IMAGES_NOT_ALLOWED,
    JOB_NOT_ADMITTED,
    PROVIDER_NOT_ENABLED,
    REQUEST_INVALID,
    REQUEST_TOO_LARGE,
    SCHEMA_UNSUPPORTED,
    GeminiVlmProvider,
    estimated_inline_request_bytes,
    gemini_http_options,
    gemini_provider_from_settings,
    official_gemini_client,
)
from image_correction.paths import ProjectPaths
from image_correction.requirement_ledger import (
    PlannerAttemptOutcome,
    PlannerEscalationFailureCode,
)
from image_correction.requirement_planner import PlannerProviderError
from image_correction.route_a_reply_capture import ReplyCapture
from image_correction.secrets import SecretLoader
from image_correction.vlm_providers import (
    ProviderImage,
    ProviderRequest,
    ProviderSetupError,
)
from tests.support.call_waits import wait_for_call
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit import gemini_vlm_fixtures as fx
from tests.unit.gemini_vlm_fixtures import (
    LEDGER_PATH,
    MODEL,
    Clock,
    job_digest,
    manifest_for,
    with_changes,
)

pytestmark = pytest.mark.usefixtures("no_network")

# Owned dummies: never a real credential. The first has the Google key shape, the second does not.
DUMMY_KEY = "AIza" + "DummyKeyForTestsOnly0123456789_abcdefg"
PLAIN_KEY = "dummy-vlm-key-for-tests-0123456789"
KEY_FILE = ".secrets/gemini-vlm.api-key"
SCHEMA = {
    "type": "object",
    "properties": {"pick": {"type": "string"}},
    "required": ["pick"],
    "additionalProperties": False,
}
REPLY = '{"pick": "a"}'
IMAGES: dict[str, Any] = {
    "image_transfer": {
        "max_transfer_bytes": 4_194_304,
        "max_edge_px": 1024,
        "min_edge_px": 64,
        "max_aspect_error": 0.01,
    },
    "max_images_per_call": 2,
    "image_tokens_upper": 2000,
}
# One call at the fixture prices: ~1.0 USD per Mtok in, 2.0 out. The monthly credit is far above it.
SPENT = ("succeeded", "ambiguous")


def png(width: int = 256, height: int = 256) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 120, 200)).save(buffer, format="PNG")
    return buffer.getvalue()


def response(
    text: str | None = REPLY,
    *,
    model_version: object = MODEL,
    finish: object = "STOP",
    usage: object | None = ...,
    parts: list[object] | None = None,
    candidates: object | None = ...,
    block_reason: object = None,
) -> SimpleNamespace:
    """A ``GenerateContentResponse`` double carrying only the attributes the adapter reads."""

    if usage is ...:
        usage = SimpleNamespace(
            prompt_token_count=100,
            cached_content_token_count=0,
            candidates_token_count=20,
            thoughts_token_count=5,
            tool_use_prompt_token_count=0,
            total_token_count=125,
        )
    if parts is None:
        parts = [SimpleNamespace(text=text, thought=None)]
    if candidates is ...:
        candidates = [
            SimpleNamespace(
                finish_reason=SimpleNamespace(name=finish) if isinstance(finish, str) else finish,
                content=SimpleNamespace(parts=parts),
            )
        ]
    return SimpleNamespace(
        model_version=model_version,
        usage_metadata=usage,
        candidates=candidates,
        prompt_feedback=SimpleNamespace(block_reason=block_reason),
    )


class FakeModels:
    def __init__(self, behaviour: Any) -> None:
        self.behaviour = behaviour
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        behaviour = self.behaviour
        if isinstance(behaviour, BaseException):
            raise behaviour
        if callable(behaviour):
            return await behaviour()
        return behaviour


class FakeClient:
    """The two-level SDK client surface the adapter uses (``aio.models`` and the two closes)."""

    def __init__(self, behaviour: Any) -> None:
        self.models = FakeModels(behaviour)
        self.aio = SimpleNamespace(models=self.models, aclose=self._aclose)
        self.closed: list[str] = []

    async def _aclose(self) -> None:
        self.closed.append("aio")

    def close(self) -> None:
        self.closed.append("sync")


class SpyLoader(SecretLoader):
    reads: ClassVar[list[str]] = []

    def load(self, configured_path: str | Path) -> Any:
        SpyLoader.reads.append(str(configured_path))
        return super().load(configured_path)


@dataclass
class Rig:
    root: Path
    provider: GeminiVlmProvider
    ledger: GeminiVlmCallLedger
    behaviour: Any
    builds: list[dict[str, Any]] = field(default_factory=list)
    clients: list[FakeClient] = field(default_factory=list)

    @property
    def calls(self) -> list[dict[str, Any]]:
        return [call for client in self.clients for call in client.models.calls]

    def rows(self) -> list[tuple[str, dict[str, Any]]]:
        """(state, receipt) of every ledger row, oldest first."""

        with closing(sqlite3.connect(self.root / LEDGER_PATH)) as connection:
            found = connection.execute(
                "SELECT state, receipt_json FROM gemini_vlm_reservations ORDER BY rowid"
            ).fetchall()
        return [(state, json.loads(receipt or "{}")) for state, receipt in found]

    def states(self) -> list[str]:
        return [state for state, _ in self.rows()]

    def ledger_bytes(self) -> bytes:
        return (self.root / LEDGER_PATH).read_bytes()


def write_key(root: Path, text: str) -> None:
    """An owned dummy key file below the test root, restricted as the loader's policy demands."""

    secrets = root / ".secrets"
    secrets.mkdir(exist_ok=True)
    path = secrets / "gemini-vlm.api-key"
    path.write_text(text, encoding="utf-8", newline="")
    restrict_file_permissions(path)


def make_rig(
    root: Path,
    behaviour: Any = None,
    *,
    key: str | None = DUMMY_KEY,
    jobs: int = 8,
    stage: str = "concept_select",
    job_mode: str = fx.MODE,
    build_error: Exception | None = None,
    overrides: dict[str, Any] | None = None,
    **changes: Any,
) -> Rig:
    raw = with_changes({**(overrides or {}), **changes})
    settings, manifest = manifest_for(raw, jobs, job_mode)
    root.mkdir(parents=True, exist_ok=True)
    paths = ProjectPaths(root)
    if key is not None:
        write_key(root, key + "\n")
    ledger = GeminiVlmCallLedger(paths, settings, manifest, clock=Clock())
    SpyLoader.reads.clear()
    chosen = behaviour if behaviour is not None else response()
    rig = Rig(root, None, ledger, chosen)  # type: ignore[arg-type]

    def factory(*, api_key: str, trust_env: bool, http_options: types.HttpOptions) -> FakeClient:
        rig.builds.append(
            {"api_key": api_key, "trust_env": trust_env, "http_options": http_options}
        )
        if build_error is not None:
            raise build_error
        client = FakeClient(rig.behaviour)
        rig.clients.append(client)
        return client

    rig.provider = GeminiVlmProvider(
        settings=settings,
        manifest=manifest,
        ledger=ledger,
        secret_loader=SpyLoader(paths),
        stage=stage,
        call_prefix="gv",
        model_id=settings.model,
        client_factory=factory,
    )
    return rig


def request_for(
    index: int = 0,
    *,
    user_text: str = "pick one",
    system_text: str = "system",
    schema: dict[str, Any] | None = None,
    images: tuple[ProviderImage, ...] = (),
) -> ProviderRequest:
    return ProviderRequest(
        call_id=f"gemini-vlm:{index}",
        prompt_revision="rev-1",
        system_text=system_text,
        user_text=user_text,
        schema=SCHEMA if schema is None else schema,
        images=images,
    )


async def run_job(
    rig: Rig,
    request: ProviderRequest | None = None,
    *,
    job: int = 0,
    allow_cloud: object = True,
    sha: str | None = None,
    role_cap: int | None = None,
    deadline_seconds: float = 20.0,
    validate: Callable[[Any], Any] | None = None,
    seen: ReplyCapture | None = None,
) -> Any:
    """Admission and the call in one task, as the stage does (the binding is per task)."""

    refusal = rig.provider.admission_refusal(
        allow_cloud=allow_cloud,  # type: ignore[arg-type]
        original_prompt_sha256=job_digest(job) if sha is None else sha,
    )
    assert refusal is None, refusal
    return await rig.provider.complete(
        request or request_for(job),
        validate or (lambda payload: payload),
        job_id=f"job-{job}",
        deadline=asyncio.get_running_loop().time() + deadline_seconds,
        role_cap=role_cap,
        seen=seen if seen is not None else ReplyCapture(),
    )


def call(rig: Rig, **kwargs: Any) -> Any:
    return asyncio.run(run_job(rig, **kwargs))


def fails(rig: Rig, **kwargs: Any) -> PlannerProviderError:
    with pytest.raises(PlannerProviderError) as raised:
        call(rig, **kwargs)
    return raised.value


def nothing_happened(rig: Rig) -> None:
    """No key read, no client, no ledger row: the refusal came first."""

    assert SpyLoader.reads == []
    assert rig.builds == []
    assert rig.calls == []
    assert rig.states() == []


# ----------------------------------------------------------------------------- the happy path


def test_a_call_returns_the_reply_and_settles_the_row_from_its_usage(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    seen = ReplyCapture()

    reply = call(rig, seen=seen)

    assert reply.content == REPLY and reply.identity_verified is True
    assert len(reply.sha256) == 64 and seen.text == REPLY and seen.code is None
    ((state, receipt),) = rig.rows()
    assert state == "succeeded"
    assert receipt["prompt_tokens"] == 100 and receipt["candidate_tokens"] == 20
    assert receipt["thought_tokens"] == 5 and receipt["total_tokens"] == 125
    assert receipt["identity_verified"] is True and receipt["model_version"] == MODEL
    assert receipt["runtime_revision"] == GEMINI_VLM_RUNTIME_REVISION
    assert receipt["finish_reason"] == "STOP" and receipt["response_sha256"] == reply.sha256
    assert rig.ledger.counts() == {"succeeded": 1}
    assert [client.closed for client in rig.clients] == [["aio", "sync"]]


def test_the_provider_reports_its_family_arm_and_a_gemini_prefixed_call_id(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)

    provider = rig.provider

    assert (provider.provider_id, provider.metered, provider.model_id) == ("gemini", True, MODEL)
    assert provider.arm.arm_role == "concept_select" and provider.vlm_stage is None
    identifier = asyncio.run(provider.call_id("job-0", "kw-1"))
    assert identifier.startswith("gv") and identifier == asyncio.run(
        provider.call_id("job-0", "kw-1")
    )
    assert identifier != asyncio.run(provider.call_id("job-0", "kw-2"))
    assert "credentials=<none>" in repr(provider) and "AIza" not in repr(provider)


# ----------------------------------------------------------------------- admission and ordering


@pytest.mark.parametrize("allow_cloud", [False, None, 1, "true", 0, "yes"])
def test_a_job_without_allow_cloud_true_is_refused_before_anything_happens(
    project_tmp: Path, allow_cloud: object
) -> None:
    rig = make_rig(project_tmp)

    refusal = rig.provider.admission_refusal(
        allow_cloud=allow_cloud,  # type: ignore[arg-type]
        original_prompt_sha256=job_digest(0),
    )

    assert refusal == "cloud_not_allowed"
    nothing_happened(rig)


@pytest.mark.parametrize("sha", [fx.digest("an unregistered job"), "", job_digest(0).upper(), None])
def test_a_job_off_the_registered_list_is_refused_before_anything_happens(
    project_tmp: Path, sha: object
) -> None:
    rig = make_rig(project_tmp)

    refusal = rig.provider.admission_refusal(
        allow_cloud=True,
        original_prompt_sha256=sha,  # type: ignore[arg-type]
    )

    assert refusal == "job_not_registered"
    nothing_happened(rig)


def test_a_complete_without_an_admission_in_its_task_is_refused_untouched(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)

    async def without_admission() -> None:
        await rig.provider.complete(
            request_for(),
            lambda payload: payload,
            job_id="job-0",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=None,
            seen=ReplyCapture(),
        )

    with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
        asyncio.run(without_admission())
    nothing_happened(rig)


def test_a_refused_admission_drops_the_binding_of_an_earlier_admitted_job(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)

    async def admitted_then_refused() -> None:
        assert (
            rig.provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(0))
            is None
        )
        assert (
            rig.provider.admission_refusal(allow_cloud=False, original_prompt_sha256=job_digest(0))
            == "cloud_not_allowed"
        )
        await rig.provider.complete(
            request_for(),
            lambda payload: payload,
            job_id="job-0",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=None,
            seen=ReplyCapture(),
        )

    with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
        asyncio.run(admitted_then_refused())
    nothing_happened(rig)


def test_the_ledger_refuses_a_job_that_is_not_the_one_admitted_for_that_job_id(
    project_tmp: Path,
) -> None:
    # Admission binds job 0's digest; the ledger row carries it, so job 1's id cannot reuse it.
    rig = make_rig(project_tmp)

    async def first() -> None:
        await run_job(rig, job=0)

    asyncio.run(first())

    async def second() -> None:
        assert (
            rig.provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(1))
            is None
        )
        await rig.provider.complete(
            request_for(1),
            lambda payload: payload,
            job_id="job-0",
            deadline=asyncio.get_running_loop().time() + 10,
            role_cap=None,
            seen=ReplyCapture(),
        )

    # Decision 475 ruling: the id of another registered job is "not admitted", not a ledger error.
    with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
        asyncio.run(second())
    assert rig.states() == ["succeeded"] and len(rig.calls) == 1


def test_a_stage_the_provider_was_not_built_for_cannot_be_constructed(project_tmp: Path) -> None:
    with pytest.raises(ProviderSetupError, match=PROVIDER_NOT_ENABLED):
        make_rig(project_tmp, stage="verification")


def test_a_disabled_block_or_another_model_cannot_be_constructed(project_tmp: Path) -> None:
    with pytest.raises(ProviderSetupError, match=PROVIDER_NOT_ENABLED):
        make_rig(project_tmp / "a", enabled=False)
    rig = make_rig(project_tmp / "b")
    with pytest.raises(ProviderSetupError, match=REQUEST_INVALID):
        GeminiVlmProvider(
            settings=rig.provider._settings,
            manifest=rig.provider._manifest,
            ledger=rig.ledger,
            secret_loader=SecretLoader(ProjectPaths(project_tmp / "b")),
            stage="concept_select",
            call_prefix="gv",
            model_id="gemini-other",
        )


@pytest.mark.parametrize("prefix", ["", "-x", "a b", "a" * 65, "é"])
def test_a_bad_call_prefix_cannot_be_constructed(project_tmp: Path, prefix: str) -> None:
    rig = make_rig(project_tmp)

    with pytest.raises(ProviderSetupError, match=REQUEST_INVALID):
        GeminiVlmProvider(
            settings=rig.provider._settings,
            manifest=rig.provider._manifest,
            ledger=rig.ledger,
            secret_loader=SecretLoader(ProjectPaths(project_tmp)),
            stage="concept_select",
            call_prefix=prefix,
            model_id=MODEL,
        )


# ------------------------------------------------------------------------------- request checks


def test_images_are_refused_when_the_profile_sends_none_before_any_access(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)
    request = request_for(images=(ProviderImage("source", "image/png", png()),))

    with pytest.raises(ProviderSetupError, match=IMAGES_NOT_ALLOWED):
        call(rig, request=request)
    nothing_happened(rig)


@pytest.mark.parametrize(
    "image",
    [
        ProviderImage("x", "image/gif", b"GIF89a-not-allowed"),
        ProviderImage("x", "image/png", b""),
        ProviderImage("x", "image/png", b"not an image at all" * 4000),
        ProviderImage("x", "text/plain", b"hello"),
    ],
    ids=["gif", "empty", "undecodable-oversize", "text"],
)
def test_an_unfit_image_is_refused_before_any_access(project_tmp: Path, image: Any) -> None:
    rig = make_rig(
        project_tmp,
        send_images=True,
        images={
            **IMAGES,
            "image_transfer": {**IMAGES["image_transfer"], "max_transfer_bytes": 1024},
        },
    )

    with pytest.raises(ProviderSetupError, match=IMAGE_UNFIT):
        call(rig, request=request_for(images=(image,)))
    nothing_happened(rig)


def test_more_images_than_the_profile_allows_are_refused_before_any_access(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, send_images=True, images=IMAGES)
    images = tuple(ProviderImage(f"i{n}", "image/png", png()) for n in range(3))

    with pytest.raises(ProviderSetupError, match=REQUEST_INVALID):
        call(rig, request=request_for(images=images))
    nothing_happened(rig)


def test_images_go_inline_after_the_fit_and_raise_the_worst_case_by_the_profile_bound(
    project_tmp: Path,
) -> None:
    plain = make_rig(project_tmp / "plain")
    with_image = make_rig(project_tmp / "image", send_images=True, images=IMAGES)
    source = png(2048, 2048)

    call(plain)
    call(with_image, request=request_for(images=(ProviderImage("source", "image/png", source),)))

    (sent,) = with_image.calls
    parts = sent["contents"].parts
    assert parts[0].text == "pick one" and len(parts) == 3
    assert parts[1].text == "IMAGE_LABEL: source"
    inline = parts[2].inline_data
    assert inline.mime_type == "image/png" and 0 < len(inline.data) <= 4_194_304
    assert with_image.rows()[0][1]["images"] == 1
    bound_plain = plain.rows()[0][1]["input_tokens_upper_bound"]
    bound_image = with_image.rows()[0][1]["input_tokens_upper_bound"]
    assert bound_image - bound_plain >= IMAGES["image_tokens_upper"]


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "object", "patternProperties": {"^a": {"type": "string"}}},
        {"type": "object", "properties": {"a": {"oneOf": [{"type": "string"}]}}},
        {"type": "object", "additionalProperties": True},
        {"$ref": "#/$defs/missing"},
    ],
)
def test_a_schema_outside_the_provider_subset_is_refused_before_any_access(
    project_tmp: Path, schema: dict[str, Any]
) -> None:
    rig = make_rig(project_tmp)

    with pytest.raises(ProviderSetupError, match=SCHEMA_UNSUPPORTED):
        call(rig, request=request_for(schema=schema))
    nothing_happened(rig)


@pytest.mark.parametrize("where", ["user_text", "system_text", "schema"])
def test_a_request_holding_the_key_is_refused_before_a_client_or_a_row(
    project_tmp: Path, where: str
) -> None:
    rig = make_rig(project_tmp, key=PLAIN_KEY)
    request = request_for()
    if where == "user_text":
        request = request_for(user_text=f"here is {PLAIN_KEY}")
    elif where == "system_text":
        request = request_for(system_text=f"rule {PLAIN_KEY}")
    else:
        request = request_for(
            schema={**SCHEMA, "description": f"note {PLAIN_KEY}"},
        )

    with pytest.raises(ProviderSetupError, match=REQUEST_INVALID):
        call(rig, request=request)

    assert rig.builds == [] and rig.states() == []


@pytest.mark.parametrize(
    "request_changes",
    [{"user_text": 3}, {"system_text": None}, {"call_id": 5}, {"prompt_revision": b"x"}],
)
def test_a_malformed_request_is_refused_before_any_access(
    project_tmp: Path, request_changes: dict[str, Any]
) -> None:
    rig = make_rig(project_tmp)
    request = request_for()
    broken = ProviderRequest(
        call_id=request_changes.get("call_id", request.call_id),
        prompt_revision=request_changes.get("prompt_revision", request.prompt_revision),
        system_text=request_changes.get("system_text", request.system_text),
        user_text=request_changes.get("user_text", request.user_text),
        schema=request.schema,
    )

    with pytest.raises(ProviderSetupError, match=REQUEST_INVALID):
        call(rig, request=broken)
    nothing_happened(rig)


def test_the_inline_request_size_counts_text_schema_and_base64_images() -> None:
    schema = b'{"a":1}'

    assert estimated_inline_request_bytes("sys", "usr", schema, ()) == 3 + 3 + len(schema)
    # base64 is 4 bytes per started group of 3.
    assert estimated_inline_request_bytes("", "", b"", (1,)) == 4
    assert estimated_inline_request_bytes("", "", b"", (3,)) == 4
    assert estimated_inline_request_bytes("", "", b"", (4,)) == 8
    assert estimated_inline_request_bytes("", "", b"", (3, 3)) == 8
    # Multi-byte text counts as UTF-8 bytes, not characters.
    assert estimated_inline_request_bytes("é", "日", b"", ()) == 2 + 3


def inline_estimate(rig: Rig, request: ProviderRequest) -> int:
    prepared = asyncio.run(rig.provider._prepare(request))
    return estimated_inline_request_bytes(
        request.system_text,
        request.user_text + "".join(image.label_text for image in prepared.images),
        provider_module._canonical(prepared.schema),
        tuple(len(image.data) for image in prepared.images),
    )


def test_an_inline_request_over_the_documented_limit_is_refused_before_any_access(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Protocol-bound: the API counts text, system instruction and inline bytes together."""

    rig = make_rig(project_tmp, send_images=True, images=IMAGES)
    text = request_for()
    estimate = inline_estimate(rig, text)
    assert estimate > 4  # the text is part of the sum
    monkeypatch.setattr(provider_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", estimate - 1)

    with pytest.raises(ProviderSetupError, match=REQUEST_TOO_LARGE) as raised:
        call(rig, request=text)
    assert str(estimate) in str(raised.value) and "inline limit" in str(raised.value)
    # No scale of the picture fits beside the text either.
    with pytest.raises(ProviderSetupError, match=REQUEST_TOO_LARGE):
        call(rig, request=request_for(images=(ProviderImage("source", "image/png", png()),)))
    nothing_happened(rig)


def noise_png(seed: int, edge: int = 300) -> bytes:
    """A picture that PNG cannot compress, so its size follows its pixel count."""

    data = random.Random(seed).randbytes(edge * edge * 3)
    buffer = io.BytesIO()
    Image.frombytes("RGB", (edge, edge), data).save(buffer, format="PNG")
    return buffer.getvalue()


def test_a_set_over_the_inline_limit_is_scaled_together_and_no_picture_is_dropped(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp, send_images=True, images=IMAGES)
    pictures = (noise_png(1), noise_png(2))
    request = request_for(
        images=tuple(
            ProviderImage(label, "image/png", data)
            for label, data in zip(("SOURCE", "CANDIDATE"), pictures, strict=True)
        )
    )
    limit = inline_estimate(rig, request) // 2
    monkeypatch.setattr(provider_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", limit)
    seen = ReplyCapture()

    call(rig, request=request, seen=seen)

    assert inline_estimate(rig, request) <= limit
    parts = rig.calls[0]["contents"].parts
    assert [part.text for part in parts if part.text] == [
        "pick one",
        "IMAGE_LABEL: SOURCE",
        "IMAGE_LABEL: CANDIDATE",
    ]
    sent = [part.inline_data.data for part in parts if part.inline_data]
    assert [record["original_sha256"] for record in seen.image_transfers] == [
        hashlib.sha256(data).hexdigest() for data in pictures
    ]
    assert [record["transfer_sha256"] for record in seen.image_transfers] == [
        hashlib.sha256(data).hexdigest() for data in sent
    ]
    assert all(record["transfer_scaled"] for record in seen.image_transfers)


def test_a_picture_label_is_part_of_the_request_identity_and_of_the_token_bound(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, send_images=True, images=IMAGES)

    def prepared(label: str) -> Any:
        request = request_for(images=(ProviderImage(label, "image/png", png()),))
        return asyncio.run(rig.provider._prepare(request))

    source, candidate = prepared("SOURCE"), prepared("CANDIDATE")
    assert source.request_sha256 != candidate.request_sha256
    assert candidate.usd_call.input_tokens_upper > source.usd_call.input_tokens_upper
    with pytest.raises(ProviderSetupError, match=IMAGE_UNFIT):
        prepared(" ")
    nothing_happened(rig)


def test_an_inline_request_exactly_at_the_limit_is_sent(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp, send_images=True, images=IMAGES)
    request = request_for(images=(ProviderImage("source", "image/png", png(512, 512)),))
    monkeypatch.setattr(
        provider_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", inline_estimate(rig, request)
    )

    call(rig, request=request)

    assert len(rig.calls) == 1 and rig.states() == ["succeeded"]


def test_the_inline_limit_reads_the_documented_20mb_as_decimal() -> None:
    # Google writes "20MB"; the stricter reading (20,000,000 bytes, not 20 MiB) fails closed.
    assert provider_module.GEMINI_INLINE_REQUEST_BYTE_LIMIT == 20_000_000


@pytest.mark.parametrize(
    ("estimate", "sent"), [(20_000_000, True), (20_000_001, False)], ids=["at-limit", "over-limit"]
)
def test_the_inline_limit_boundary_is_exactly_twenty_million_bytes(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, estimate: int, sent: bool
) -> None:
    """The real constant: an estimate of exactly 20,000,000 bytes is sent, 20,000,001 is refused.
    The estimator is pinned to the boundary values (its own arithmetic is tested above)."""

    rig = make_rig(project_tmp, send_images=True, images=IMAGES)
    request = request_for(images=(ProviderImage("source", "image/png", png(512, 512)),))
    # The text alone (no picture sizes) is what the joint fit asks for first.
    monkeypatch.setattr(
        provider_module,
        "estimated_inline_request_bytes",
        lambda _system, _user, _schema, sizes: estimate if sizes else 0,
    )

    if sent:
        call(rig, request=request)
        assert len(rig.calls) == 1 and rig.states() == ["succeeded"]
    else:
        with pytest.raises(ProviderSetupError, match=REQUEST_TOO_LARGE):
            call(rig, request=request)
        nothing_happened(rig)


def test_the_order_of_side_effects_is_checks_then_key_then_client_then_row_then_network(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Pins the order of ``complete``: no check may slip behind a side effect, and the reservation
    row exists before the network is touched. The key and the client come first on purpose: a
    setup failure there leaves no row (see the comment in ``complete``)."""

    rig = make_rig(project_tmp)
    events: list[str] = []
    original_load = SpyLoader.load
    original_reserve = rig.ledger.reserve
    original_dispatch = rig.ledger.dispatch
    original_factory = rig.provider._client_factory

    def load(self: SpyLoader, path: Any) -> Any:
        events.append("key")
        return original_load(self, path)

    def factory(**kwargs: Any) -> Any:
        events.append("client")
        return original_factory(**kwargs)

    def reserve(*args: Any, **kwargs: Any) -> Any:
        events.append("reserve")
        return original_reserve(*args, **kwargs)

    def dispatch(*args: Any, **kwargs: Any) -> Any:
        events.append("dispatch")
        return original_dispatch(*args, **kwargs)

    async def generate(**kwargs: Any) -> Any:
        events.append("network")
        assert rig.states() == ["dispatch_started"]  # the row is written before the call
        return response()

    monkeypatch.setattr(SpyLoader, "load", load)
    monkeypatch.setattr(rig.ledger, "reserve", reserve)
    monkeypatch.setattr(rig.ledger, "dispatch", dispatch)
    monkeypatch.setattr(rig.provider, "_client_factory", factory)
    rig.behaviour = generate  # FakeModels awaits a callable behaviour

    call(rig)

    assert events == ["key", "client", "reserve", "dispatch", "network"]


@pytest.mark.parametrize(
    "refusal",
    ["cloud", "unregistered", "images", "schema", "too-large", "shape"],
)
def test_every_refusal_precedes_every_side_effect(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch, refusal: str
) -> None:
    """Table-driven order check: each pre-network refusal leaves the key unread, no client built
    and no row written (the spies would show any of them)."""

    rig = make_rig(project_tmp)
    request = request_for()
    allow_cloud: object = True
    sha: str | None = None
    if refusal == "images":
        request = request_for(images=(ProviderImage("source", "image/png", png()),))
    elif refusal == "schema":
        request = request_for(schema={"type": "object", "additionalProperties": True})
    elif refusal == "too-large":
        monkeypatch.setattr(provider_module, "GEMINI_INLINE_REQUEST_BYTE_LIMIT", 1)
    elif refusal == "shape":
        request = ProviderRequest(
            call_id="gemini-vlm:0",
            prompt_revision="rev-1",
            system_text="system",
            user_text=3,  # type: ignore[arg-type]
            schema=SCHEMA,
        )
    elif refusal == "cloud":
        allow_cloud = 1
    else:
        sha = "0" * 64

    async def refused_admission_then_complete() -> None:
        refusal_code = rig.provider.admission_refusal(
            allow_cloud=allow_cloud,  # type: ignore[arg-type]
            original_prompt_sha256=job_digest(0) if sha is None else sha,
        )
        assert refusal_code is not None
        await rig.provider.complete(
            request,
            lambda payload: payload,
            job_id="job-0",
            deadline=asyncio.get_running_loop().time() + 20.0,
            role_cap=None,
            seen=ReplyCapture(),
        )

    if refusal in {"cloud", "unregistered"}:
        # The stage stops at the refusal; a caller that went on anyway still gets nothing.
        with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
            asyncio.run(refused_admission_then_complete())
    else:
        with pytest.raises(ProviderSetupError):
            call(rig, request=request)

    nothing_happened(rig)


# --------------------------------------------------------------------------------- the wire


def test_the_request_reaches_the_sdk_inline_with_no_tools_no_cache_and_one_attempt(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)

    call(rig)

    (sent,) = rig.calls
    assert set(sent) == {"model", "contents", "config"}
    assert sent["model"] == MODEL
    config = sent["config"]
    assert config.system_instruction == "system"
    assert config.response_mime_type == "application/json"
    assert config.response_json_schema == SCHEMA
    assert config.temperature == 0.0 and config.max_output_tokens == 500
    assert config.candidate_count == 1
    assert config.thinking_config.thinking_level == types.ThinkingLevel.MINIMAL
    assert config.automatic_function_calling.disable is True
    assert not config.tools and not config.cached_content and not config.tool_config
    assert not config.response_schema and not config.safety_settings
    http = config.http_options
    assert http.base_url == GEMINI_API_ORIGIN
    assert http.retry_options.attempts == 1
    assert http.client_args == {"follow_redirects": False}
    assert http.async_client_args == {"follow_redirects": False}
    assert 0 < http.timeout <= 30_000
    assert [part.text for part in sent["contents"].parts] == ["pick one"]
    (build,) = rig.builds
    assert build["api_key"] == DUMMY_KEY
    assert build["http_options"].base_url == GEMINI_API_ORIGIN
    assert build["http_options"].retry_options.attempts == 1


@pytest.mark.parametrize(
    ("changes", "check"),
    [
        ({"max_output_tokens": 77}, lambda c: c.max_output_tokens == 77),
        ({"thinking_level": "high"}, lambda c: c.thinking_config.thinking_level.name == "HIGH"),
        ({"thinking_level": None}, lambda c: c.thinking_config is None),
        ({"sampling_temperature": 1.25}, lambda c: c.temperature == 1.25),
        ({"sampling_temperature": None}, lambda c: c.temperature is None),
    ],
    ids=["max_output_tokens", "thinking-high", "thinking-null", "temperature", "temperature-null"],
)
def test_each_request_profile_value_reaches_the_wire(
    project_tmp: Path, changes: dict[str, Any], check: Callable[[Any], bool]
) -> None:
    rig = make_rig(project_tmp, **changes)

    call(rig)

    assert check(rig.calls[0]["config"])


def test_the_profile_timeout_bounds_the_sdk_timeout_and_the_job_deadline_bounds_both(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, timeout_seconds=12.5)

    call(rig, deadline_seconds=100.0)
    call(rig, job=1, deadline_seconds=3.0)

    assert rig.builds[0]["http_options"].timeout == 12_500
    assert 0 < rig.builds[1]["http_options"].timeout <= 3_000
    assert rig.calls[1]["config"].http_options.timeout <= 3_000


def test_an_exhausted_deadline_sends_nothing_and_counts_nothing(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)

    error = fails(rig, deadline_seconds=-1.0)

    assert error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert rig.states() == [] and rig.calls == []


def test_the_origin_is_pinned_even_when_the_environment_redirects_the_sdk(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Construct-only, no request: the SDK's own env override must lose to the explicit origin.
    monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", "https://attacker.invalid/")
    monkeypatch.setenv("GOOGLE_GENAI_USE_VERTEXAI", "true")
    monkeypatch.setenv("GOOGLE_API_KEY", "env-key-must-not-win")

    for trust_env in (False, True):
        client = official_gemini_client(
            api_key=DUMMY_KEY, trust_env=trust_env, http_options=gemini_http_options(10.0)
        )
        try:
            api = client._api_client  # type: ignore[attr-defined]
            assert api.vertexai is False
            assert api._http_options.base_url == GEMINI_API_ORIGIN
            assert api.api_key == DUMMY_KEY
        finally:
            client.close()


@pytest.mark.parametrize("trust_env", [False, True])
def test_the_profile_trust_env_reaches_the_client_factory(
    project_tmp: Path, trust_env: bool
) -> None:
    """Decision 479 override test: the profile value, not a source constant, is what the factory
    receives on every call."""

    rig = make_rig(project_tmp, **{"transport.trust_env": trust_env})

    call(rig)

    assert [build["trust_env"] for build in rig.builds] == [trust_env]


# ---------------------------------------------------------------------------------- secrets


def test_the_key_goes_to_the_sdk_only_and_appears_in_no_record(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, key=PLAIN_KEY)

    call(rig)

    assert [build["api_key"] for build in rig.builds] == [PLAIN_KEY]
    assert PLAIN_KEY.encode() not in rig.ledger_bytes()
    assert PLAIN_KEY not in repr(rig.provider) and PLAIN_KEY not in repr(rig.ledger)
    sent = rig.calls[0]
    assert PLAIN_KEY not in repr(sent["config"]) and PLAIN_KEY not in repr(sent["contents"])
    assert SpyLoader.reads == [KEY_FILE]


@pytest.mark.parametrize(
    "key",
    [None, "", "has a space", "two\nlines", "tab\tkey", "ключ"],
    ids=["missing-file", "empty", "space", "two-lines", "tab", "non-ascii"],
)
def test_an_unusable_key_file_refuses_before_a_client_or_a_row(
    project_tmp: Path, key: str | None
) -> None:
    rig = make_rig(project_tmp, key=None)
    if key is not None:
        write_key(project_tmp, key)

    with pytest.raises(Exception) as raised:  # SecretLoadError or a request refusal
        call(rig)

    assert type(raised.value).__name__ in {"SecretLoadError", "ProviderSetupError"}
    assert key is None or "ключ" not in str(raised.value)
    assert rig.builds == [] and rig.states() == []


def test_a_client_that_cannot_be_built_is_a_setup_refusal_that_names_no_secret(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, build_error=RuntimeError(f"boom {DUMMY_KEY}"))

    with pytest.raises(ProviderSetupError, match=CLIENT_UNAVAILABLE) as raised:
        call(rig)

    assert DUMMY_KEY not in str(raised.value) and raised.value.__cause__ is None
    assert raised.value.__suppress_context__ is True
    assert rig.states() == []


def test_a_reply_that_echoes_the_key_is_dropped_and_leaves_no_text(project_tmp: Path) -> None:
    echoed = json.dumps({"pick": f"x {PLAIN_KEY} y"})
    rig = make_rig(project_tmp, response(echoed), key=PLAIN_KEY)
    seen = ReplyCapture()

    error = fails(rig, seen=seen)

    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert seen.code == "credential_in_reply" and seen.text is None
    assert error.response_sha256 is not None
    assert rig.states() == ["succeeded"]
    assert PLAIN_KEY.encode() not in rig.ledger_bytes()


def test_a_reply_shaped_like_a_google_key_is_dropped_whatever_the_configured_key(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, response(json.dumps({"pick": DUMMY_KEY})), key=PLAIN_KEY)
    seen = ReplyCapture()

    fails(rig, seen=seen)

    assert seen.code == "credential_in_reply" and seen.text is None


@pytest.mark.parametrize(
    "echoed",
    [
        "AIza" + "x" * 20,  # below the 35 the old Gemini-only pattern needed
        "AIza" + "x" * 34,
        "sk-ant-",
        "sk-proj-",
        "hf_" + "y" * 20,
        "sk-" + "z1" * 10,
        "-----BEGIN PRIVATE KEY-----",
    ],
)
def test_a_reply_that_spells_any_shared_credential_shape_is_dropped(
    project_tmp: Path, echoed: str
) -> None:
    rig = make_rig(project_tmp, response(json.dumps({"pick": echoed})), key=PLAIN_KEY)
    seen = ReplyCapture()

    fails(rig, seen=seen)

    assert seen.code == "credential_in_reply" and seen.text is None


@pytest.mark.parametrize("plain", ["AIza" + "x" * 19, "hf_" + "y" * 19, "sk-ant", "plain answer"])
def test_a_reply_below_every_shared_credential_floor_is_kept(project_tmp: Path, plain: str) -> None:
    rig = make_rig(project_tmp, response(json.dumps({"pick": plain})), key=PLAIN_KEY)
    seen = ReplyCapture()

    reply = call(rig, seen=seen)

    assert seen.code is None and seen.text is not None
    assert reply is not None


# ----------------------------------------------------------------------- the failure matrix


def api_error(code: int) -> genai_errors.APIError:
    cls = genai_errors.ClientError if code < 500 else genai_errors.ServerError
    return cls(code, {"error": {"message": f"secret-ish detail {DUMMY_KEY}", "status": "X"}})


TRANSPORT_CASES: list[tuple[str, Any, PlannerAttemptOutcome, str, bool]] = [
    ("timeout", TimeoutError(), PlannerAttemptOutcome.DEADLINE_EXCEEDED, "ambiguous", False),
    (
        "httpx-timeout",
        httpx.ReadTimeout("slow"),
        PlannerAttemptOutcome.DEADLINE_EXCEEDED,
        "ambiguous",
        False,
    ),
    ("http-408", api_error(408), PlannerAttemptOutcome.DEADLINE_EXCEEDED, "ambiguous", False),
    ("http-504", api_error(504), PlannerAttemptOutcome.DEADLINE_EXCEEDED, "ambiguous", False),
    ("http-429", api_error(429), PlannerAttemptOutcome.RATE_LIMITED, "api_error", True),
    ("http-400", api_error(400), PlannerAttemptOutcome.PROVIDER_FAILURE, "api_error", False),
    ("http-403", api_error(403), PlannerAttemptOutcome.PROVIDER_FAILURE, "api_error", False),
    ("http-500", api_error(500), PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous", False),
    ("http-503", api_error(503), PlannerAttemptOutcome.PROVIDER_FAILURE, "ambiguous", False),
    (
        "network",
        httpx.ConnectError("down"),
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        "ambiguous",
        False,
    ),
    (
        "unexpected",
        RuntimeError(f"bug {DUMMY_KEY}"),
        PlannerAttemptOutcome.PROVIDER_FAILURE,
        "ambiguous",
        False,
    ),
]


@pytest.mark.parametrize(
    ("name", "raised", "outcome", "state", "retry_safe"),
    TRANSPORT_CASES,
    ids=[row[0] for row in TRANSPORT_CASES],
)
def test_a_transport_failure_is_a_closed_outcome_with_the_ledger_state_of_its_class(
    project_tmp: Path,
    name: str,
    raised: BaseException,
    outcome: PlannerAttemptOutcome,
    state: str,
    retry_safe: bool,
) -> None:
    rig = make_rig(project_tmp, raised)

    error = fails(rig)

    assert error.outcome is outcome and error.retry_safe is retry_safe
    assert error.__cause__ is None and DUMMY_KEY not in repr(error) + str(error)
    assert rig.states() == [state]
    assert len(rig.calls) == 1, "a failed call is never re-sent behind the ledger"
    assert DUMMY_KEY.encode() not in rig.ledger_bytes()
    assert [client.closed for client in rig.clients] == [["aio", "sync"]]


def test_every_failure_class_names_a_known_state_and_a_consistent_escalation_code() -> None:
    for code, failure in FAILURE_CLASSES.items():
        assert failure.state in {"succeeded", "ambiguous", "api_error"}, code
        if failure.escalation is not None:
            PlannerProviderError(failure.outcome, escalation_failure_code=failure.escalation)


REPLY_CASES: list[tuple[str, Any, str | None, PlannerAttemptOutcome]] = [
    (
        "safety-finish",
        response(None, finish="SAFETY", parts=[]),
        None,
        PlannerAttemptOutcome.SAFETY_BLOCKED,
    ),
    (
        "prompt-blocked",
        response(None, candidates=[], block_reason="SAFETY"),
        None,
        PlannerAttemptOutcome.SAFETY_BLOCKED,
    ),
    (
        "empty-candidates",
        response(None, candidates=[]),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "no-candidates",
        response(None, candidates=None),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "two-candidates",
        response(
            candidates=[
                SimpleNamespace(
                    finish_reason=SimpleNamespace(name="STOP"),
                    content=SimpleNamespace(parts=[SimpleNamespace(text=REPLY)]),
                )
            ]
            * 2
        ),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "max-tokens",
        response('{"pick": "a', finish="MAX_TOKENS"),
        "truncated",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "other-finish",
        response(finish="OTHER"),
        "stop_reason_unexpected",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "missing-finish",
        response(finish=None),
        "stop_reason_unexpected",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "no-parts",
        response(
            parts=None,
            candidates=[
                SimpleNamespace(
                    finish_reason=SimpleNamespace(name="STOP"), content=SimpleNamespace(parts=None)
                )
            ],
        ),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "two-answer-parts",
        response(parts=[SimpleNamespace(text=REPLY), SimpleNamespace(text=REPLY)]),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "thought-only",
        response(parts=[SimpleNamespace(text=REPLY, thought=True)]),
        "content_blocks_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "blank-text",
        response("   "),
        "text_block_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "non-text-part",
        response(parts=[SimpleNamespace(text=None, thought=None)]),
        "text_block_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    (
        "oversize",
        response(json.dumps({"pick": "a" * 5000})),
        "text_block_invalid",
        PlannerAttemptOutcome.RESPONSE_FAILURE,
    ),
    ("not-json", response("pick: a"), None, PlannerAttemptOutcome.RESPONSE_FAILURE),
    ("json-array", response("[1]"), None, PlannerAttemptOutcome.RESPONSE_FAILURE),
    ("json-scalar", response('"a"'), None, PlannerAttemptOutcome.RESPONSE_FAILURE),
    ("deep-json", response("[" * 400 + "]" * 400), None, PlannerAttemptOutcome.RESPONSE_FAILURE),
]


@pytest.mark.parametrize(
    ("name", "reply", "code", "outcome"), REPLY_CASES, ids=[row[0] for row in REPLY_CASES]
)
def test_a_response_without_a_usable_reply_is_a_closed_failure_that_is_still_billed(
    project_tmp: Path,
    name: str,
    reply: Any,
    code: str | None,
    outcome: PlannerAttemptOutcome,
) -> None:
    rig = make_rig(project_tmp, reply)
    seen = ReplyCapture()

    error = fails(rig, seen=seen)

    assert error.outcome is outcome
    assert seen.code == code
    assert rig.states() == ["succeeded"], "a response that arrived is spent"
    assert rig.rows()[0][1]["prompt_tokens"] == 100
    assert len(rig.calls) == 1


def test_a_truncated_reply_carries_the_output_truncated_escalation_code(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, response('{"pick": "a', finish="MAX_TOKENS"))

    error = fails(rig)

    assert error.escalation_failure_code is PlannerEscalationFailureCode.OUTPUT_TRUNCATED


def test_the_stage_validator_refusal_is_a_reply_failure_with_the_text_kept_for_its_parser(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)
    seen = ReplyCapture()

    def refuse(_: Any) -> None:
        raise ValueError("not a valid selection")

    error = fails(rig, validate=refuse, seen=seen)

    assert error.outcome is PlannerAttemptOutcome.RESPONSE_FAILURE
    assert seen.text == REPLY and seen.code is None
    assert rig.states() == ["succeeded"]


def test_a_thought_part_next_to_the_answer_is_ignored(project_tmp: Path) -> None:
    reply = response(
        parts=[SimpleNamespace(text="thinking...", thought=True), SimpleNamespace(text=REPLY)]
    )
    rig = make_rig(project_tmp, reply)

    assert call(rig).content == REPLY


# ------------------------------------------------------------------------------------ identity


@pytest.mark.parametrize(
    ("model_version", "verified"),
    [
        (MODEL, True),
        (MODEL + " ", False),
        (" " + MODEL, False),
        (MODEL.upper(), False),
        (MODEL + "-001", False),
        ("models/" + MODEL, False),
        ("", False),
        (None, False),
        (3, False),
        (b"gemini", False),
        (MODEL.replace("-", chr(0x2010)), False),
    ],
)
def test_identity_is_verified_only_by_a_byte_equal_model_version(
    project_tmp: Path, model_version: object, verified: bool
) -> None:
    rig = make_rig(project_tmp, response(model_version=model_version))

    reply = call(rig)

    assert reply.identity_verified is verified
    assert rig.rows()[0][1]["identity_verified"] is verified
    assert rig.calls[0]["model"] == MODEL, "the request names the model; the reply must prove it"


def test_a_response_without_a_model_version_attribute_is_unverified(project_tmp: Path) -> None:
    reply = response()
    del reply.model_version
    rig = make_rig(project_tmp, reply)

    assert call(rig).identity_verified is False


@given(version=st.text(max_size=60))
@hypothesis_settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
def test_property_only_the_exact_model_name_verifies(project_tmp: Path, version: str) -> None:
    rig = make_rig(project_tmp / f"p{abs(hash(version))}", response(model_version=version))

    reply = call(rig)

    assert reply.identity_verified is (version == MODEL)


# ------------------------------------------------------------------------ settlement and usage


@pytest.mark.parametrize(
    "usage",
    [
        None,
        SimpleNamespace(),
        SimpleNamespace(prompt_token_count=-1, candidates_token_count=3),
        SimpleNamespace(prompt_token_count=True, candidates_token_count=3),
        SimpleNamespace(prompt_token_count=1.5, candidates_token_count=3),
        SimpleNamespace(prompt_token_count="9", candidates_token_count=3),
        SimpleNamespace(candidates_token_count=3),
    ],
    ids=["none", "empty", "negative", "bool", "float", "string", "no-prompt"],
)
def test_a_response_without_consistent_usage_is_settled_at_its_worst_case(
    project_tmp: Path, usage: object
) -> None:
    worst = make_rig(project_tmp / "worst", response(usage=usage))
    exact = make_rig(project_tmp / "exact")

    call(worst)
    call(exact)

    assert worst.states() == ["succeeded"]
    worst_usd = worst.ledger.usd_status().month_spend
    exact_usd = exact.ledger.usd_status().month_spend
    assert worst_usd > exact_usd, "unknown usage must never settle below the measured amount"


def test_a_measured_usage_settles_below_the_worst_case_reservation(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)

    call(rig)

    status = rig.ledger.usd_status()
    assert 0 < float(status.month_spend) < fx.CALL_COST_USD


# ----------------------------------------------------------- caps, the API-error stop and resume


def test_the_job_cap_refuses_the_next_call_without_sending_and_counts_nothing(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, max_calls_per_job=1)
    call(rig)

    error = fails(rig, request=request_for(5))

    assert error.outcome is PlannerAttemptOutcome.RATE_LIMITED
    assert error.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    assert rig.states() == ["succeeded"] and len(rig.calls) == 1


def test_the_role_cap_is_the_stage_value_and_refuses_at_the_boundary(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    call(rig, role_cap=2)
    call(rig, request=request_for(1), role_cap=2)

    error = fails(rig, request=request_for(2), role_cap=2)

    assert error.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    assert rig.states() == ["succeeded", "succeeded"]


def test_the_window_cap_refuses_with_the_arm_window_code(project_tmp: Path) -> None:
    rig = make_rig(project_tmp, overrides={"window.max_window_calls": 1}, jobs=1)
    call(rig)

    error = fails(rig, request=request_for(9))

    assert error.escalation_failure_code is PlannerEscalationFailureCode.ARM_WINDOW_EXHAUSTED
    assert len(rig.calls) == 1


def test_a_usd_credit_below_one_worst_case_call_refuses_before_a_client_call(
    project_tmp: Path,
) -> None:
    rig = make_rig(
        project_tmp, overrides={"usd.monthly_credit_usd": {"2033-05": 0.001, "2033-06": 0.001}}
    )

    error = fails(rig)

    assert error.escalation_failure_code is PlannerEscalationFailureCode.USD_BUDGET_EXHAUSTED
    assert rig.calls == [] and rig.states() == []


def test_the_api_error_stop_blocks_the_next_job_after_rejected_requests(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, api_error(429), max_api_errors=1)
    fails(rig, job=0)
    assert rig.states() == ["api_error"]

    error = fails(rig, job=1)

    assert error.escalation_failure_code is PlannerEscalationFailureCode.BUDGET_EXHAUSTED
    assert len(rig.calls) == 1, "the stop held the second call back"


def test_a_server_error_stays_counted_at_its_worst_case_not_as_an_api_error(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, api_error(503))
    fails(rig)

    assert rig.states() == ["ambiguous"]
    spent = float(rig.ledger.usd_status().month_spend)
    assert 0 < spent <= fx.CALL_COST_USD * 1.5


def test_a_job_with_ledger_rows_reports_them_so_the_stage_refuses_a_resumed_run(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp)
    assert asyncio.run(rig.provider.reservations("job-0")) == 0

    call(rig)

    assert asyncio.run(rig.provider.reservations("job-0")) == 1
    assert asyncio.run(rig.provider.reservations("job-1")) == 0
    assert asyncio.run(rig.provider.reservations("bad id with spaces")) is None


def test_a_repeated_call_id_is_never_sent_twice_or_counted_twice(project_tmp: Path) -> None:
    rig = make_rig(project_tmp)
    call(rig)

    with pytest.raises(PlannerProviderError):
        call(rig)

    assert rig.states() == ["succeeded"] and len(rig.calls) == 1


def test_a_failure_never_falls_back_to_another_family_or_a_second_request(
    project_tmp: Path,
) -> None:
    rig = make_rig(project_tmp, api_error(500))

    fails(rig)

    assert len(rig.calls) == 1 and len(rig.builds) == 1


# --------------------------------------------------------------------- cancel and crash points


def test_a_cancel_during_the_call_leaves_the_row_counted_and_closes_the_client(
    project_tmp: Path,
) -> None:
    started = asyncio.Event
    holder: dict[str, Any] = {}

    async def hang() -> None:
        holder["started"].set()
        await asyncio.sleep(60)

    rig = make_rig(project_tmp, hang)

    async def scenario() -> None:
        holder["started"] = started()
        task = asyncio.create_task(run_job(rig))
        await holder["started"].wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())

    assert rig.states() == ["ambiguous"], "a cancelled dispatched call may have been billed"
    assert [client.closed for client in rig.clients] == [["aio", "sync"]]


def test_the_sdk_deadline_ends_a_hung_call_as_a_timeout_counted_at_its_worst_case(
    project_tmp: Path,
) -> None:
    async def hang() -> None:
        await asyncio.sleep(60)

    rig = make_rig(project_tmp, hang)

    error = fails(rig, deadline_seconds=0.3)

    assert error.outcome is PlannerAttemptOutcome.DEADLINE_EXCEEDED
    assert rig.states() == ["ambiguous"]


def test_a_ledger_that_cannot_record_the_settlement_leaves_the_row_in_flight_and_says_so(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp)

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(rig.ledger, "settle", broken)

    error = fails(rig)

    assert error.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert rig.states() == ["dispatch_started"], "an unsettled row stays counted"
    assert [client.closed for client in rig.clients] == [["aio", "sync"]]


def test_a_failed_dispatch_mark_sends_nothing_and_cancels_the_reservation(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp)

    def refuse(*_: Any, **__: Any) -> None:
        from image_correction.gemini_vlm_ledger import GeminiVlmLedgerError

        raise GeminiVlmLedgerError()

    monkeypatch.setattr(rig.ledger, "dispatch", refuse)

    error = fails(rig)

    assert error.outcome is PlannerAttemptOutcome.PROVIDER_FAILURE
    assert rig.calls == [] and rig.states() == ["cancelled"]


def test_a_cancel_while_the_dispatch_mark_is_written_sends_nothing_and_never_undercounts(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rig = make_rig(project_tmp)
    original = rig.ledger.dispatch
    entered = threading.Event()
    release = threading.Event()

    def held(reservation: Any, is_active: Any = None) -> None:
        entered.set()
        assert release.wait(20)
        original(reservation, is_active)

    monkeypatch.setattr(rig.ledger, "dispatch", held)

    async def scenario() -> None:
        task = asyncio.create_task(run_job(rig))
        try:
            await wait_for_call(entered.is_set, "Gemini dispatch mark was never entered")
        finally:
            task.cancel()
            release.set()
            await wait_for_call(task.done, "cancelled Gemini call did not finish")
        with pytest.raises(asyncio.CancelledError):
            task.result()

    asyncio.run(scenario())

    assert rig.calls == []
    # The mark was written before the cancel was honoured: the row stays counted (never cancelled
    # back to zero), because a dispatched call is never treated as unsent.
    assert rig.states() == ["dispatch_started"]
    assert [client.closed for client in rig.clients] == [["aio", "sync"]]


# ------------------------------------------------------------------------------- concurrency


def test_two_concurrent_jobs_keep_their_own_binding_and_rows(project_tmp: Path) -> None:
    gate_open = asyncio.Event
    holder: dict[str, Any] = {}

    async def answer() -> SimpleNamespace:
        await holder["gate"].wait()
        return response()

    rig = make_rig(project_tmp, answer)

    async def scenario() -> list[Any]:
        holder["gate"] = gate_open()
        first = asyncio.create_task(run_job(rig, job=0))
        second = asyncio.create_task(run_job(rig, job=1))
        try:
            await wait_for_call(
                lambda: len(rig.calls) >= 2, "both Gemini calls must reach the gate"
            )
        finally:
            holder["gate"].set()
            replies = await asyncio.gather(first, second)
        return list(replies)

    replies = asyncio.run(scenario())

    assert all(reply.identity_verified for reply in replies)
    assert rig.states() == ["succeeded", "succeeded"]
    with closing(sqlite3.connect(project_tmp / LEDGER_PATH)) as connection:
        rows = connection.execute(
            "SELECT job_id, original_sha256 FROM gemini_vlm_reservations ORDER BY job_id"
        ).fetchall()
    assert rows == [("job-0", job_digest(0)), ("job-1", job_digest(1))]


# ---------------------------------------------------------------------------------- the factory


def resolved_for(root: Path, **changes: Any) -> SimpleNamespace:
    raw = with_changes(changes)
    settings, data = fx.bound(raw, fx.registered_jobs(8))
    manifest_path = root / settings.window.job_manifest_path
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_bytes(data)
    return SimpleNamespace(
        settings=SimpleNamespace(gemini_vlm=settings, policy=SimpleNamespace(allow_cloud=True)),
        project_paths=ProjectPaths(root),
    )


def factory_kwargs(**extra: Any) -> dict[str, Any]:
    return {
        "stage": "concept_select",
        "model_id": MODEL,
        "call_prefix": "gv",
        "client_factory": lambda **_: None,
        **extra,
    }


def test_the_factory_builds_a_provider_from_the_resolved_profile(project_tmp: Path) -> None:
    resolved = resolved_for(project_tmp)
    SpyLoader.reads.clear()

    provider = gemini_provider_from_settings(resolved, **factory_kwargs())

    assert isinstance(provider, GeminiVlmProvider) and provider.model_id == MODEL
    assert SpyLoader.reads == [], "building the provider reads no credential"
    assert (
        provider.admission_refusal(allow_cloud=True, original_prompt_sha256=job_digest(0)) is None
    )


@pytest.mark.parametrize(
    ("changes", "mutate"),
    [
        ({}, lambda r: setattr(r.settings, "gemini_vlm", None)),
        ({"enabled": False}, lambda r: None),
        ({}, lambda r: setattr(r.settings.policy, "allow_cloud", False)),
        ({}, lambda r: setattr(r.settings.policy, "allow_cloud", 1)),
    ],
    ids=["no-block", "disabled", "cloud-off", "cloud-truthy"],
)
def test_the_factory_refuses_without_an_enabled_block_and_allow_cloud_true(
    project_tmp: Path, changes: dict[str, Any], mutate: Callable[[Any], None]
) -> None:
    resolved = resolved_for(project_tmp, **changes)
    mutate(resolved)

    with pytest.raises(ProviderSetupError, match=PROVIDER_NOT_ENABLED):
        gemini_provider_from_settings(resolved, **factory_kwargs())


def test_the_factory_refuses_a_missing_stage_and_a_tampered_job_list(project_tmp: Path) -> None:
    resolved = resolved_for(project_tmp)
    with pytest.raises(ProviderSetupError, match=PROVIDER_NOT_ENABLED):
        gemini_provider_from_settings(resolved, **factory_kwargs(stage=None))

    manifest_path = project_tmp / resolved.settings.gemini_vlm.window.job_manifest_path
    manifest_path.write_bytes(manifest_path.read_bytes() + b" ")
    with pytest.raises(ProviderSetupError, match=JOB_NOT_ADMITTED):
        gemini_provider_from_settings(resolved, **factory_kwargs())


def test_the_factory_refuses_an_sdk_other_than_the_verified_one(
    project_tmp: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.metadata

    from image_correction import gemini_vlm_provider

    resolved = resolved_for(project_tmp)
    monkeypatch.setattr(importlib.metadata, "version", lambda _: "2.22.0")

    with pytest.raises(ProviderSetupError, match=gemini_vlm_provider.SDK_UNAVAILABLE):
        gemini_provider_from_settings(
            resolved, stage="concept_select", model_id=MODEL, call_prefix="gv"
        )


def test_the_factory_leaves_every_other_ledger_untouched(project_tmp: Path) -> None:
    resolved = resolved_for(project_tmp)

    gemini_provider_from_settings(resolved, **factory_kwargs())

    created = sorted(path.name for path in (project_tmp / "runs").rglob("*") if path.is_file())
    assert all("gemini" in name or "call-ledger" in name for name in created), created
