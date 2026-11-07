"""Shared rig of the Gemini edit-stage tests (decision 526): labelled doubles, no network.

A real ``GeminiVlmCallLedger`` under the test's project directory, a pinned job manifest of edit
jobs, an owned dummy key file and a fake SDK client. One rig builds the providers of both edit
stages over ONE ledger, which is exactly the shared window under test.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from google.genai import types

from image_correction.gemini_vlm_ledger import GeminiVlmCallLedger
from image_correction.gemini_vlm_manifest import GeminiJobManifest, parse_gemini_job_manifest
from image_correction.gemini_vlm_provider import GeminiVlmProvider
from image_correction.gemini_vlm_settings import GeminiVlmSettings
from image_correction.paths import ProjectPaths
from tests.unit.gemini_vlm_fixtures import LEDGER_PATH, Clock, bound, digest, with_changes
from tests.unit.test_gemini_vlm_provider import (
    DUMMY_KEY,
    IMAGES,
    FakeClient,
    SpyLoader,
    response,
    write_key,
)

EDIT_MODE: Final = "edit"
PLANNER_PREFIX: Final = "gemini-edit-merged"
VERIFIER_PREFIX: Final = "gemini-edit-verify"


def edit_digest(index: int) -> str:
    """The original-prompt digest of registered edit job ``index``."""

    return digest(f"original-edit-prompt-{index}")


def edit_changes(**changes: Any) -> dict[str, Any]:
    """The test profile of an edit window: both edit stages, images on, a stage ledger for both."""

    base: dict[str, Any] = {
        "stages": ["edit_planner", "edit_verifier"],
        "stage_limits": {"edit_planner": 20, "edit_verifier": 20},
        "send_images": True,
        "images": IMAGES,
    }
    merged = {**base, **changes}
    # The stage block is declared exactly when the stage is listed (no repair unless a test asks).
    if "edit_planner" not in merged:
        merged["edit_planner"] = (
            {"repair_attempts": 0} if "edit_planner" in merged["stages"] else None
        )
    return merged


def edit_manifest(
    changes: dict[str, Any],
    jobs: int,
    digests: tuple[str, ...] | None = None,
    mode: str = EDIT_MODE,
) -> tuple[GeminiVlmSettings, GeminiJobManifest]:
    names = digests if digests is not None else tuple(edit_digest(index) for index in range(jobs))
    registered = [(mode, name) for name in names]
    settings, data = bound(with_changes(changes), registered)
    return settings, parse_gemini_job_manifest(data, settings)


class Responder:
    """A scripted SDK behaviour that sees the request; ``fn(kwargs)`` returns the response."""

    def __init__(self, fn: Callable[[dict[str, Any]], Any]) -> None:
        self.fn = fn


def request_text(kwargs: dict[str, Any]) -> str:
    """The user text of an SDK call (the first text part of its contents)."""

    for part in kwargs["contents"].parts:
        if getattr(part, "text", None) is not None:
            return str(part.text)
    raise AssertionError("the SDK call carries no text part")


@dataclass
class EditRig:
    root: Path
    settings: GeminiVlmSettings
    manifest: GeminiJobManifest
    ledger: GeminiVlmCallLedger
    behaviour: Any
    builds: list[dict[str, Any]] = field(default_factory=list)
    clients: list[FakeClient] = field(default_factory=list)

    def provider(
        self, stage: str, prefix: str, *, ledger: GeminiVlmCallLedger | None = None
    ) -> GeminiVlmProvider:
        def factory(
            *, api_key: str, trust_env: bool, http_options: types.HttpOptions
        ) -> FakeClient:
            self.builds.append(
                {"api_key": api_key, "trust_env": trust_env, "http_options": http_options}
            )
            client = FakeClient(self.behaviour)
            if isinstance(self.behaviour, Responder):
                scripted = self.behaviour
                models = client.models

                async def generate_content(**kwargs: Any) -> Any:
                    models.calls.append(kwargs)
                    return scripted.fn(kwargs)

                models.generate_content = generate_content  # type: ignore[method-assign]
            self.clients.append(client)
            return client

        return GeminiVlmProvider(
            settings=self.settings,
            manifest=self.manifest,
            ledger=ledger or self.ledger,
            secret_loader=SpyLoader(ProjectPaths(self.root)),
            stage=stage,
            call_prefix=prefix,
            model_id=self.settings.model,
            client_factory=factory,
        )

    def second_ledger(self) -> GeminiVlmCallLedger:
        """Another ledger object on the SAME file (a second process of the same window)."""

        return GeminiVlmCallLedger(
            ProjectPaths(self.root), self.settings, self.manifest, clock=Clock()
        )

    @property
    def calls(self) -> list[dict[str, Any]]:
        return [call for client in self.clients for call in client.models.calls]

    def rows(self) -> list[tuple[str, str, dict[str, Any]]]:
        """(stage, state, receipt) of every reservation, oldest first."""

        with closing(sqlite3.connect(self.root / LEDGER_PATH)) as connection:
            found = connection.execute(
                "SELECT stage, state, receipt_json FROM gemini_vlm_reservations ORDER BY rowid"
            ).fetchall()
        return [(stage, state, json.loads(receipt or "{}")) for stage, state, receipt in found]

    def stages(self) -> list[str]:
        return [stage for stage, _, _ in self.rows()]


def make_edit_rig(
    root: Path,
    behaviour: Any = None,
    *,
    jobs: int = 8,
    digests: tuple[str, ...] | None = None,
    key: str | None = DUMMY_KEY,
    mode: str = EDIT_MODE,
    **changes: Any,
) -> EditRig:
    all_changes = edit_changes(**changes)
    settings, manifest = edit_manifest(all_changes, jobs, digests, mode)
    root.mkdir(parents=True, exist_ok=True)
    if key is not None:
        write_key(root, key + "\n")
    ledger = GeminiVlmCallLedger(ProjectPaths(root), settings, manifest, clock=Clock())
    SpyLoader.reads.clear()
    chosen: Callable[[], Any] | Any = behaviour if behaviour is not None else response()
    return EditRig(root, settings, manifest, ledger, chosen)
