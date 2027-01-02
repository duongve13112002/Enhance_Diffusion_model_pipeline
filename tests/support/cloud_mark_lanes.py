"""Labelled lane doubles of the cloud source-mark inventory: OpenAI, Claude and Gemini.

Each lane builds a full profile with ``mark_inventory`` on that provider, writes its pinned job
manifest and replaces only the SDK transport. The profile load, the request codecs, the manifests
and the SQLite spend ledgers are real. Nothing here is live evidence.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import closing
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

# Warm: the SDK imports this on the first ``client.responses`` access, inside the call timeout.
import openai.resources.responses  # noqa: F401
import pytest
import yaml

from image_correction import claude_client, gemini_vlm_provider
from image_correction.claude_arm_manifest import manifest_document
from image_correction.claude_call_ledger import ClaudeCallLedger
from image_correction.claude_settings import ArmLimits, ClaudeSettings
from image_correction.config import ResolvedRuntimeSettings, RuntimeSettings
from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import gemini_manifest_document, load_gemini_job_manifest
from image_correction.gemini_vlm_settings import GeminiVlmSettings
from image_correction.openai_vlm_ledger import OpenAILedger
from image_correction.openai_vlm_provider import transfer_receipt
from image_correction.openai_vlm_settings import MARK_INVENTORY_STAGE, registered_stage
from image_correction.paths import ProjectPaths
from image_correction.vlm_providers import ProviderImage
from tests.support.tracked_profiles import SOURCE_MARKS_ENFORCE_OVERLAY
from tests.support.vlm_backend_profiles import bind_used_roles
from tests.unit import claude_fixtures
from tests.unit.test_claude_arm_config import overlaid
from tests.unit.test_gemini_vlm_provider import FakeClient as GeminiClientDouble
from tests.unit.test_gemini_vlm_provider import response as gemini_response
from tests.unit.test_openai_count_route import resolved as openai_resolved
from tests.unit.test_openai_visual_verifier import _sample, raw_profile
from tests.unit.test_openai_vlm import mock_sdk
from tests.unit.test_vlm_gaps_1b_config import committed_dev, with_window

ROOT = Path(__file__).resolve().parents[2]
ROLE = MARK_INVENTORY_STAGE
JOB = "offline-mark-job"
ORIGINAL = "c" * 64
PARENT = "b" * 64  # The generation key that ``openai_resolved`` registers.
LANES = ("openai", "claude", "gemini")
CLAUDE_DECISION = "514"
# The wire payload of a call -> the JSON text the double answers.
Reply = Callable[[dict[str, Any]], str]


def _strings(value: Any) -> Iterator[str]:
    """Every string of an SDK request, in order."""

    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _strings(item)
    elif getattr(value, "parts", None) is not None:
        yield from _strings(value.parts)
    elif isinstance(getattr(value, "text", None), str):
        yield value.text


def question(request: Any) -> dict[str, Any]:
    """The user payload of a wire request: the one JSON object with the request binding."""

    for text in _strings(request):
        if text.startswith("{") and '"request_sha256"' in text:
            loaded = json.loads(text)
            assert isinstance(loaded, dict)
            return loaded
    raise AssertionError("the wire request has no mark payload")


def shown(value: Any) -> Iterator[bytes]:
    """The picture bytes of a wire request, in order."""

    if isinstance(value, str) and value.startswith("data:image"):
        yield base64.b64decode(value.partition(",")[2])
    elif isinstance(value, dict):
        if value.get("type") == "base64":
            yield base64.b64decode(value["data"])
        else:
            for item in value.values():
                yield from shown(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from shown(item)
    elif getattr(value, "parts", None) is not None:
        yield from shown(value.parts)
    elif getattr(value, "inline_data", None) is not None:
        yield value.inline_data.data


@dataclass
class Deployed:
    """One deployed lane: its settings, the requests the SDK double saw and its ledger."""

    resolved: ResolvedRuntimeSettings
    debits: Callable[[], int]
    calls: list[Any] = field(default_factory=list)


def source_marks(raw: dict[str, Any], provider: str, model: str) -> dict[str, Any]:
    """Turn the gate on in ``raw`` with the inventory on ``provider``."""

    overlay = yaml.safe_load(
        (ROOT / "configs/overlays" / SOURCE_MARKS_ENFORCE_OVERLAY).read_text(encoding="utf-8")
    )
    marks = copy.deepcopy(overlay["correction"]["source_marks"])
    marks["mark_inventory"] |= {
        "provider_id": provider,
        "model_id": model,
        "timeout_seconds": 5.0,
        "max_calls_per_job": 2,
        "max_marks": 4,
        "authority": "block_only",
        "max_response_bytes": 4096,
    }
    raw["correction"]["source_marks"] = marks
    raw["text_verification"] = copy.deepcopy(overlay["text_verification"])
    return raw


def raw_settings(lane: str, *, chat: bool = False, **changes: Any) -> dict[str, Any]:
    """A full profile whose ``mark_inventory`` runs on ``lane`` with its grant."""

    raw = copy.deepcopy(_profile(lane, chat))
    raw["correction"]["source_marks"]["mark_inventory"] |= changes
    return raw


@cache
def _profile(lane: str, chat: bool) -> dict[str, Any]:
    if lane == "openai":
        raw = raw_profile(edit=False, generate=False, chat=chat)
        block = raw["openai_vlm"]
        block["window"]["role_limits"][ROLE] = 4
        block["window"]["max_calls_per_job"] = sum(block["window"]["role_limits"].values()) * (
            1 + block["max_retries"]
        )
        source_marks(raw, lane, block["model"])
        raw["vlm_role_backends"][ROLE] = "picture"
        return raw
    if lane == "claude":
        raw = overlaid("dev")
        escalation = raw["claude"]["escalation"]
        escalation["primary_vlm_arm"] |= {
            "authorizing_decision": CLAUDE_DECISION,
            "granted_roles": ["merged_vlm_primary", ROLE],
        }
        escalation["budget"] |= {
            "max_calls_per_job": 8,
            "usd": claude_fixtures.unrestricted_usd(escalation["budget"]["usd"]),
        }
        raw["claude"]["role_inference"][ROLE] = dict(raw["claude"]["role_inference"]["sam_concept"])
        # A new window makes the arm model the placer: the post-edit check stays local.
        add = raw["correction"]["review"]["automatic_add"]["post_edit_verification"]
        add["verifiers"] = [{"provider_id": "local", "model_id": "qwen35-2b"}]
        source_marks(raw, lane, escalation["model_id"])
        return bind_used_roles(raw)
    raw = with_window(committed_dev(), ROLE)
    usd = raw["gemini_vlm"]["usd"]
    usd |= {
        key: value
        for key, value in claude_fixtures.unrestricted_usd(usd).items()
        if key in {"time_zone", "pacing", "monthly_credit_usd"}
    }
    source_marks(raw, lane, raw["gemini_vlm"]["model"])
    return bind_used_roles(raw)


def _pin(root: Path, window: dict[str, Any], data: bytes) -> None:
    path = root / window["job_manifest_path"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    window["job_manifest_sha256"] = hashlib.sha256(data).hexdigest()


def _scripted(calls: list[Any], replies: Sequence[Reply]) -> Callable[[Any], str]:
    waiting = list(replies)

    def answer(request: Any) -> str:
        calls.append(request)
        return waiting.pop(0)(question(request))

    return answer


def deploy(
    lane: str,
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any],
    replies: Sequence[Reply],
    *,
    source: bytes,
    original: str = ORIGINAL,
    runtime_source: bool = False,
) -> Deployed:
    """Pin a manifest that lists the edit of ``original`` and double the SDK of ``lane``."""

    if lane == "openai":
        return _openai(root, monkeypatch, raw, replies, source, original, runtime_source)
    if lane == "claude":
        return _claude(root, monkeypatch, raw, replies, original)
    return _gemini(root, monkeypatch, raw, replies, original)


def _openai(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any],
    replies: Sequence[Reply],
    source: bytes,
    original: str,
    runtime_source: bool,
) -> Deployed:
    chat = raw["openai_vlm"]["wire_api"] == "chat_completions"
    first: Any = {"runtime": "source"}
    if not runtime_source:
        first = transfer_receipt(0, ProviderImage("SOURCE", "image/png", source))
    receipts = [first, {"runtime": "candidate"}]
    resolved = openai_resolved(
        root, raw, {original: [{"role": ROLE, "receipts": receipts}]}, linked=runtime_source
    )
    calls = mock_sdk(
        monkeypatch,
        [lambda body, reply=reply: _sample(chat, reply(question(body))) for reply in replies],
        chat=chat,
    )
    settings = resolved.settings.openai_vlm
    assert settings is not None

    def debits() -> int:
        ledger = OpenAILedger(root_paths, settings, stage=registered_stage(ROLE, "edit"))
        return ledger.reservations(JOB)

    root_paths = resolved.project_paths
    return Deployed(resolved, debits, calls)


def _claude(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any],
    replies: Sequence[Reply],
    original: str,
) -> Deployed:
    limits = ArmLimits.of(ClaudeSettings.model_validate(raw["claude"]))
    data = manifest_document(CLAUDE_DECISION, [("edit", original)], limits)
    _pin(root, raw["claude"]["escalation"]["primary_vlm_arm"], data)
    resolved = ResolvedRuntimeSettings(
        RuntimeSettings.model_validate(raw), claude_fixtures.paths(root), {}, {}, {}
    )
    claude = resolved.settings.claude
    assert claude is not None
    calls: list[Any] = []
    answer = _scripted(calls, replies)

    class Client(claude_fixtures.FakeClient):
        async def create(self, **kwargs: Any) -> Any:
            return claude_fixtures.message(answer(kwargs["messages"]))

    monkeypatch.setattr(claude_client, "official_claude_client", lambda **_: Client())

    def debits() -> int:
        path = ClaudeCallLedger(resolved.project_paths, claude.ledger)._path
        with closing(sqlite3.connect(path)) as connection:
            # The arm window counts a call that was not released as never sent.
            row = connection.execute(
                "SELECT COUNT(*) FROM claude_arm_calls c JOIN claude_call_reservations r "
                "ON r.call_id=c.call_id WHERE r.job_id=? AND r.role=? AND r.state!='cancelled'",
                (JOB, ROLE),
            ).fetchone()
        return int(row[0])

    return Deployed(resolved, debits, calls)


def _gemini(
    root: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw: dict[str, Any],
    replies: Sequence[Reply],
    original: str,
) -> Deployed:
    unpinned = GeminiVlmSettings.model_validate(raw["gemini_vlm"])
    data = gemini_manifest_document(
        unpinned.window.authorizing_decision, [("edit", original)], unpinned.arm_limits()
    )
    _pin(root, raw["gemini_vlm"]["window"], data)
    paths = ProjectPaths(root)
    resolved = ResolvedRuntimeSettings(RuntimeSettings.model_validate(raw), paths, {}, {}, {})
    block = resolved.settings.gemini_vlm
    assert block is not None
    calls: list[Any] = []
    answer = _scripted(calls, replies)

    class Client(GeminiClientDouble):
        def __init__(self) -> None:
            super().__init__(None)
            models = self.models

            async def generate_content(**kwargs: Any) -> Any:
                return gemini_response(answer(kwargs["contents"]), model_version=unpinned.model)

            models.generate_content = generate_content  # type: ignore[method-assign]

    monkeypatch.setattr(gemini_vlm_provider, "official_gemini_client", lambda **_: Client())

    def debits() -> int:
        ledger = GeminiVlmCallLedger(paths, block, load_gemini_job_manifest(paths, block))
        return int(ledger.stage_calls_under(JOB, stage=ROLE))

    return Deployed(resolved, debits, calls)
