"""No-network contract and accounting tests for the slot-ten diagnostic."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import shutil
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import pytest
from google import genai
from google.genai import types
from PIL import Image

from image_correction.config import ResolvedRuntimeSettings, load_runtime_settings
from image_correction.contracts import CloudLogicalCallCapabilityError
from image_correction.gemini_call_ledger import (
    GeminiCallLedger,
    GeminiCallLedgerError,
    GeminiCallRole,
)
from image_correction.gemini_multimodal_protocol_probe import run_probe
from image_correction.paths import resolve_project_path
from image_correction.secrets import LoadedSecret
from tests.sqlite_support import TEST_SQLITE_POLICY

_DUMMY_KEY = "unit-test-secret-must-not-appear"


class _FakeSecretLoader:
    def __init__(self) -> None:
        self.paths: list[str] = []

    def load(self, path: str) -> LoadedSecret:
        self.paths.append(path)
        return LoadedSecret(_DUMMY_KEY)


def _fixture(
    project_root: Path,
    project_tmp: Path,
) -> tuple[ResolvedRuntimeSettings, GeminiCallLedger, _FakeSecretLoader]:
    resolved = load_runtime_settings("configs/r1-gemini-planner-e2e.example.yaml", project_root)
    # The one-time slot-ten diagnostic used the historical eleven-call profile.
    planner = resolved.settings.requirement_planner
    assert planner is not None
    settings = resolved.settings.model_copy(
        update={
            "requirement_planner": planner.model_copy(
                update={"gemini_planner_logical_call_limit": 11}
            )
        }
    )
    resolved = replace(resolved, settings=settings)
    ledger = GeminiCallLedger(
        project_root,
        project_tmp / "multimodal-probe-ledger.sqlite3",
        planner_limit=11,
        sqlite_policy=TEST_SQLITE_POLICY,
        image_edit_limit=5,
        busy_timeout_ms=5_000,
    )
    return resolved, ledger, _FakeSecretLoader()


ProbeImageFactory = Callable[..., tuple[Path, bytes, str]]


def _make_image(
    project_root: Path, created: list[Path], *, image_format: str = "PNG"
) -> tuple[Path, bytes, str]:
    test_dir = project_root / "runs" / f"multimodal-probe-test-{uuid4().hex}"
    test_dir.mkdir(parents=True)
    # Register before writing so a failed write is still removed at teardown.
    created.append(test_dir)
    path = test_dir / f"source.{image_format.lower()}"
    image = Image.new("RGB", (16, 12), color=(42, 71, 98))
    image.save(path, format=image_format)
    data = path.read_bytes()
    return path, data, hashlib.sha256(data).hexdigest()


def _cleanup_image(path: Path) -> None:
    _remove_fixture_dir(path.parent)


def _remove_fixture_dir(directory: Path) -> None:
    project_root = Path(__file__).resolve().parents[2]
    resolved = resolve_project_path(
        project_root,
        directory,
        approved_directories={"runs"},
        require_exists=True,
    )
    expected_runs = (project_root / "runs").resolve(strict=True)
    if (
        resolved.parent != expected_runs
        or not resolved.name.startswith("multimodal-probe-test-")
        or not resolved.is_dir()
    ):
        raise AssertionError("refusing to remove a path outside the unique test fixture")
    shutil.rmtree(resolved)


@contextmanager
def _probe_images(project_root: Path) -> Iterator[ProbeImageFactory]:
    """Create probe images under ``runs/`` and always remove them on exit.

    The probe only accepts images below an approved project directory, so this
    cannot use ``project_tmp``. Cleanup runs even when a test fails before its
    own ``try`` block; only a killed interpreter can still leak.
    """

    created: list[Path] = []

    def make(*, image_format: str = "PNG") -> tuple[Path, bytes, str]:
        return _make_image(project_root, created, image_format=image_format)

    try:
        yield make
    finally:
        for directory in created:
            if directory.exists():
                _remove_fixture_dir(directory)


@pytest.fixture
def make_probe_image(project_root: Path) -> Iterator[ProbeImageFactory]:
    with _probe_images(project_root) as make:
        yield make


def test_probe_images_are_removed_when_a_test_fails_before_its_cleanup(
    project_root: Path,
) -> None:
    with pytest.raises(RuntimeError, match="setup failed"), _probe_images(project_root) as make:
        image_path, _, _ = make()
        second_path, _, _ = make()
        assert image_path.is_file() and second_path.is_file()
        raise RuntimeError("setup failed before the test's own cleanup")
    assert not image_path.parent.exists()
    assert not second_path.parent.exists()


async def _seed_history(ledger: GeminiCallLedger) -> None:
    for index in range(9):
        reservation = await ledger.reserve(GeminiCallRole.PLANNER, f"prior-planner-{index}")
        assert await ledger.claim_transport_attempt(reservation)
        await ledger.settle(reservation, "failed")
    for index in range(4):
        reservation = await ledger.reserve(GeminiCallRole.IMAGE_EDIT, f"prior-image-{index}")
        assert await ledger.claim_transport_attempt(reservation)
        await ledger.settle(reservation, "completed")


def _factory(
    requests: list[httpx.Request],
    *,
    status: int = 200,
    response_text: str | None = "A lake and distant mountains.",
    expected_timeout_ms: int = 180_000,
    expected_trust_env: bool = False,
) -> Any:
    async def transport(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if status != 200:
            return httpx.Response(
                status,
                json={"error": {"code": status, "message": _DUMMY_KEY}},
                request=request,
            )
        candidates: list[dict[str, Any]] = []
        if response_text is not None:
            candidates = [
                {
                    "content": {"role": "model", "parts": [{"text": response_text}]},
                    "finishReason": "STOP",
                }
            ]
        return httpx.Response(200, json={"candidates": candidates}, request=request)

    def create(*, api_key: str, http_options: types.HttpOptions) -> genai.Client:
        assert api_key == _DUMMY_KEY
        assert http_options.timeout == expected_timeout_ms
        assert http_options.retry_options is not None
        assert http_options.retry_options.attempts == 1
        # Decision 479: the fallback block's profile value, in both transport argument dictionaries.
        assert http_options.client_args is not None and http_options.async_client_args is not None
        assert http_options.client_args["trust_env"] is expected_trust_env
        assert http_options.async_client_args["trust_env"] is expected_trust_env
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=http_options.timeout,
                retry_options=http_options.retry_options,
                async_client_args={"transport": httpx.MockTransport(transport)},
            ),
        )

    return create


@pytest.mark.asyncio
async def test_multimodal_probe_sends_only_text_then_inline_image_and_uses_slot_ten(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    image_path, image_bytes, digest = make_probe_image()
    requests: list[httpx.Request] = []
    try:
        result = await run_probe(
            resolved,
            "approved-slot-ten",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory(requests),
            call_ledger=ledger,
        )
        assert result.status == "generated"
        assert result.planner_sequence == 10
        assert result.physical_attempts == 1
        assert result.image_sha256 == digest
        assert await ledger.used(GeminiCallRole.PLANNER) == 10
        assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 4
        assert len(requests) == 1
        assert ":generateContent" in str(requests[0].url)
        body = json.loads(requests[0].content)
        assert set(body) == {"contents"}
        contents = body["contents"]
        assert len(contents) == 1 and contents[0]["role"] == "user"
        parts = contents[0]["parts"]
        assert len(parts) == 2
        assert set(parts[0]) == {"text"}
        assert parts[0]["text"] == "Describe the main visible scene in one short sentence."
        assert set(parts[1]) == {"inlineData"}
        assert parts[1]["inlineData"] == {
            "mimeType": "image/png",
            "data": base64.b64encode(image_bytes).decode("ascii"),
        }
        for key in ("systemInstruction", "generationConfig", "tools", "toolConfig"):
            assert key not in body
        assert _DUMMY_KEY not in repr(result)
        assert "A lake and distant mountains." not in repr(result)
        with pytest.raises(ValueError, match="nine planner and four image-edit"):
            await run_probe(
                resolved,
                "approved-slot-ten",
                image_path,
                digest,
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=_factory(requests),
                call_ledger=ledger,
            )
        assert len(requests) == 1
        assert len(loader.paths) == 1
        assert await ledger.used(GeminiCallRole.PLANNER) == 10
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
async def test_multimodal_probe_uses_the_fallback_blocks_trust_env(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    planner = resolved.settings.requirement_planner
    assert planner is not None and planner.gemini_fallback.trust_env is False
    fallback = planner.gemini_fallback.model_copy(update={"trust_env": True})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"requirement_planner": planner.model_copy(update={"gemini_fallback": fallback})}
        ),
    )
    await _seed_history(ledger)
    image_path, _, digest = make_probe_image()
    try:
        result = await run_probe(
            resolved,
            "trust-env-probe",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory([], expected_trust_env=True),
            call_ledger=ledger,
        )
        assert result.status == "generated"
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_case", ["hash", "outside", "media", "oversized"])
async def test_invalid_image_stops_before_secret_or_ledger_use(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
    bad_case: str,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    image_path, _, digest = make_probe_image(image_format="BMP" if bad_case == "media" else "PNG")
    created_image_path = image_path
    requests: list[httpx.Request] = []
    try:
        if bad_case == "outside":
            image_path = project_tmp / "outside.png"
            Image.new("RGB", (2, 2)).save(image_path)
            digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        elif bad_case == "hash":
            digest = "0" * 64
        elif bad_case == "oversized":
            image_path.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
            digest = hashlib.sha256(image_path.read_bytes()).hexdigest()
        with pytest.raises(ValueError):
            await run_probe(
                resolved,
                "invalid-image-probe",
                image_path,
                digest,
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=_factory(requests),
                call_ledger=ledger,
            )
        assert loader.paths == []
        assert requests == []
        assert await ledger.used(GeminiCallRole.PLANNER) == 0
    finally:
        _cleanup_image(created_image_path)
        if image_path != created_image_path:
            image_path.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_wrong_history_or_profile_stops_before_secret_and_transport(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    image_path, _, digest = make_probe_image()
    requests: list[httpx.Request] = []
    try:
        with pytest.raises(ValueError, match="nine planner and four image-edit"):
            await run_probe(
                resolved,
                "wrong-history",
                image_path,
                digest,
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=_factory(requests),
                call_ledger=ledger,
            )
        assert loader.paths == []
        assert requests == []
        planner = resolved.settings.requirement_planner
        assert planner is not None
        wrong_profile = replace(
            resolved,
            settings=resolved.settings.model_copy(
                update={
                    "requirement_planner": planner.model_copy(
                        update={"gemini_planner_logical_call_limit": 9}
                    )
                }
            ),
        )
        _, seeded_ledger, seeded_loader = _fixture(
            project_root,
            project_tmp / "seeded",
        )
        await _seed_history(seeded_ledger)
        with pytest.raises(ValueError, match="eleven-call R1 profile"):
            await run_probe(
                wrong_profile,
                "wrong-profile",
                image_path,
                digest,
                secret_loader=seeded_loader,  # type: ignore[arg-type]
                client_factory=_factory(requests),
                call_ledger=seeded_ledger,
            )
        assert seeded_loader.paths == []
        assert requests == []
        for changed_settings, error_text, case_id in (
            (
                resolved.settings.model_copy(
                    update={
                        "policy": resolved.settings.policy.model_copy(update={"allow_cloud": False})
                    }
                ),
                "eleven-call R1 profile",
                "cloud-disabled",
            ),
            (
                resolved.settings.model_copy(
                    update={
                        "requirement_planner": planner.model_copy(
                            update={
                                "gemini_fallback": planner.gemini_fallback.model_copy(
                                    update={"enabled": False}
                                )
                            }
                        )
                    }
                ),
                "eleven-call R1 profile",
                "fallback-disabled",
            ),
        ):
            no_cloud = replace(resolved, settings=changed_settings)
            with pytest.raises(ValueError, match=error_text):
                await run_probe(
                    no_cloud,
                    case_id,
                    image_path,
                    digest,
                    secret_loader=seeded_loader,  # type: ignore[arg-type]
                    client_factory=_factory(requests),
                    call_ledger=seeded_ledger,
                )
            assert seeded_loader.paths == []
            assert requests == []
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [400, 429])
async def test_provider_rejection_is_one_attempt_and_leaves_slot_eleven_unused(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
    status: int,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    image_path, _, digest = make_probe_image()
    requests: list[httpx.Request] = []
    try:
        result = await run_probe(
            resolved,
            f"http-{status}",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory(requests, status=status),
            call_ledger=ledger,
        )
        assert result.status == "provider_rejected"
        assert result.http_status == status
        assert result.physical_attempts == 1
        assert len(requests) == 1
        assert await ledger.used(GeminiCallRole.PLANNER) == 10
        assert await ledger.used(GeminiCallRole.IMAGE_EDIT) == 4
        assert _DUMMY_KEY not in repr(result)
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
async def test_competing_slot_ten_reservation_prevents_probe_transport(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    image_path, _, digest = make_probe_image()

    class RacingLedger:
        def __init__(self, inner: GeminiCallLedger) -> None:
            self.inner = inner
            self.raced = False

        def limit_for(self, role: GeminiCallRole) -> int:
            return self.inner.limit_for(role)

        async def used(self, role: GeminiCallRole) -> int:
            return await self.inner.used(role)

        async def reserve(
            self, role: GeminiCallRole, logical_call_id: str, *, expected_sequence: int
        ) -> Any:
            if not self.raced:
                self.raced = True
                await self.inner.reserve(
                    GeminiCallRole.PLANNER,
                    "other-operation",
                    expected_sequence=10,
                )
            return await self.inner.reserve(
                role, logical_call_id, expected_sequence=expected_sequence
            )

        async def claim_transport_attempt(self, reservation: Any) -> bool:
            return await self.inner.claim_transport_attempt(reservation)

        async def settle(self, reservation: Any, outcome: str) -> None:
            await self.inner.settle(reservation, outcome)

    racing_ledger = RacingLedger(ledger)
    requests: list[httpx.Request] = []
    try:
        with pytest.raises(GeminiCallLedgerError, match="expected slot"):
            await run_probe(
                resolved,
                "losing-slot-ten-race",
                image_path,
                digest,
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=_factory(requests),
                call_ledger=racing_ledger,  # type: ignore[arg-type]
            )
        assert requests == []
        assert loader.paths == ["./.secrets/gemini.api-key"]
        assert await ledger.used(GeminiCallRole.PLANNER) == 10
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
async def test_nondefault_timeout_is_used_and_client_closes(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "requirement_planner": planner.model_copy(update={"request_timeout_seconds": 42.0})
            }
        ),
    )
    image_path, _, digest = make_probe_image()
    requests: list[httpx.Request] = []
    try:
        result = await run_probe(
            resolved,
            "nondefault-timeout",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory(requests, expected_timeout_ms=42_000),
            call_ledger=ledger,
        )
        assert result.status == "generated"
        assert result.planner_sequence == 10
        assert len(requests) == 1
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
async def test_timeout_is_accounted_without_retry_and_client_closes(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    planner = resolved.settings.requirement_planner
    assert planner is not None
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={
                "requirement_planner": planner.model_copy(update={"request_timeout_seconds": 0.01})
            }
        ),
    )
    image_path, _, digest = make_probe_image()
    entered = asyncio.Event()

    class SlowModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            entered.set()
            await asyncio.Future[None]()
            raise AssertionError("unreachable")

    class SlowAsyncClient:
        def __init__(self) -> None:
            self.models = SlowModels()
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    class SlowClient:
        def __init__(self) -> None:
            self.aio = SlowAsyncClient()
            self.closed = False

        def close(self) -> None:
            self.closed = True

    client = SlowClient()

    def factory(*, api_key: str, http_options: types.HttpOptions) -> SlowClient:
        assert api_key == _DUMMY_KEY
        assert http_options.timeout == 10
        return client

    try:
        result = await run_probe(
            resolved,
            "timeout-image-text",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=factory,
            call_ledger=ledger,
        )
        assert result.status == "timed_out"
        assert result.planner_sequence == 10
        assert result.physical_attempts == 1
        assert entered.is_set()
        reservation = await ledger.reserve(
            GeminiCallRole.PLANNER,
            "multimodal-generate-probe:timeout-image-text",
            expected_sequence=10,
        )
        assert reservation.state == "timed_out"
        assert await ledger.attempts_used(reservation) == 1
        assert client.closed and client.aio.closed
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
async def test_cancelled_probe_is_accounted_and_closes_client(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    await _seed_history(ledger)
    image_path, _, digest = make_probe_image()
    entered = asyncio.Event()

    class SlowModels:
        async def generate_content(self, **kwargs: Any) -> Any:
            entered.set()
            await asyncio.Future[None]()
            raise AssertionError("unreachable")

    class SlowAsyncClient:
        def __init__(self) -> None:
            self.models = SlowModels()
            self.closed = False

        async def aclose(self) -> None:
            self.closed = True

    class SlowClient:
        def __init__(self) -> None:
            self.aio = SlowAsyncClient()
            self.closed = False

        def close(self) -> None:
            self.closed = True

    client = SlowClient()

    def factory(*, api_key: str, http_options: types.HttpOptions) -> SlowClient:
        assert api_key == _DUMMY_KEY
        return client

    try:
        task = asyncio.create_task(
            run_probe(
                resolved,
                "cancelled-image-text",
                image_path,
                digest,
                secret_loader=loader,  # type: ignore[arg-type]
                client_factory=factory,
                call_ledger=ledger,
            )
        )
        await asyncio.wait_for(entered.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        reservation = await ledger.reserve(
            GeminiCallRole.PLANNER,
            "multimodal-generate-probe:cancelled-image-text",
            expected_sequence=10,
        )
        assert reservation.state == "cancelled"
        assert await ledger.attempts_used(reservation) == 1
        assert client.closed and client.aio.closed
    finally:
        _cleanup_image(image_path)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "role"),
    [
        ("max_planner_logical_calls", "fallback planner"),
        ("max_editor_logical_calls", "Gemini cloud editor"),
    ],
)
async def test_multimodal_probe_refuses_unsupported_logical_calls_before_loader(
    project_root: Path,
    project_tmp: Path,
    make_probe_image: ProbeImageFactory,
    field: str,
    role: str,
) -> None:
    resolved, ledger, loader = _fixture(project_root, project_tmp)
    correction = resolved.settings.correction
    assert correction is not None
    budget = correction.cloud_budget.model_copy(update={field: 2})
    resolved = replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"correction": correction.model_copy(update={"cloud_budget": budget})}
        ),
    )
    image_path, _image_bytes, digest = make_probe_image()
    with pytest.raises(CloudLogicalCallCapabilityError, match=role):
        await run_probe(
            resolved,
            "unsupported-count",
            image_path,
            digest,
            secret_loader=loader,  # type: ignore[arg-type]
            client_factory=_factory([]),
            call_ledger=ledger,
        )
    assert loader.paths == []
