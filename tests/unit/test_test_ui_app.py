"""R-267: the R3 test UI app and its run manager over a labelled in-memory backend.

The backend is a test double that writes the files a driver run would; no model, service, socket
or credential is involved. The guards, the three flows, the concurrency cap, cancellation,
shutdown and the paid gate are exercised through the real ASGI app.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import yaml
from hypothesis import given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from PIL import Image

from image_correction.paths import ProjectPaths
from image_correction.test_ui.app import CSRF_HEADER, create_app
from image_correction.test_ui.labels import LabelStore
from image_correction.test_ui.paid_gate import PaidGate, WindowReading
from image_correction.test_ui.prompt_texts import PromptTextStore
from image_correction.test_ui.runs import (
    CASE_ID,
    FlowBackend,
    ProfileStatus,
    ReferenceRef,
    ReferenceUpload,
    RunManager,
    RunRefusedError,
    SourceRef,
    StageOutcome,
)
from image_correction.test_ui.settings import ProfileSettings, UiSettings
from tests.unit.test_generation_http_client import adapter, real_app

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-csrf-token"
ALL_FLOWS = frozenset({"generation", "edit", "generate_edit"})
ORIGIN = "http://127.0.0.1:8765"
GOOD = {"Origin": ORIGIN, CSRF_HEADER: TOKEN, "Content-Type": "application/json"}


def png(width: int = 4, height: int = 3, shade: int = 30) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, shade)).save(buffer, format="PNG")
    return buffer.getvalue()


SERVE_SCRIPT = ROOT / "scripts" / "r3_e2e" / "test_ui_serve.py"
LIVE1_ROW = ROOT / "tests" / "fixtures" / "test_ui" / "live-smoke-1-terminal.json"


def real_outcome(project: Path, root: Path, run_id: str) -> StageOutcome:
    """The outcome the real entry script derives from the terminal row written for ``run_id``."""

    name = "test_ui_serve_for_app_tests"
    module = sys.modules.get(name)
    if module is None:
        spec = importlib.util.spec_from_file_location(name, SERVE_SCRIPT)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    backend = module.DriverBackend(
        SimpleNamespace(), ProjectPaths(project), module.load_driver(), root=root
    )
    result: StageOutcome = backend._outcome(run_id, CASE_ID, 1)
    return result


def settings_with(**updates: Any) -> UiSettings:
    raw = yaml.safe_load((ROOT / "configs/evaluation/r3-test-ui.example.yaml").read_text("utf-8"))
    return UiSettings.model_validate(raw | updates)


def granted(settings: UiSettings, decision: str | None = "ui-1") -> UiSettings:
    profiles = [item.model_dump() for item in settings.profiles]
    profiles[1]["paid"]["window_decision"] = decision
    return UiSettings.model_validate(settings.model_dump() | {"profiles": profiles})


class FakeBackend:
    """Writes what a driver run would (terminal row, final image) and reports the outcome."""

    def accepts_references(self, _profile: ProfileSettings) -> bool:
        return True

    def __init__(self, project: Path, runs_dir: Path) -> None:
        self.project, self.runs_dir = project, runs_dir
        self.calls: list[tuple[str, str, str]] = []
        self.sources: list[SourceRef] = []
        self.references: list[tuple[ReferenceRef, ...]] = []
        self.restore_choices: list[bool | None] = []
        self.gate: asyncio.Event | None = None
        self.passed = True
        self.image = png(shade=77)
        self.final_path_override: str | None = None
        self.cancelled: list[str] = []
        self.cancel_all_calls = 0
        self.closed = False
        self.status = ProfileStatus(None, frozenset())
        # What the service's terminal row says about the result (the label-aware double; the
        # defaults keep the older tests' unlabelled rows). ``row`` replays a saved terminal row
        # through the real ``DriverBackend._outcome``; ``edit_result`` is (passed, label) of the
        # edit stage when it differs from the generation stage.
        self.label: str | None = None
        self.reason_codes: tuple[str, ...] = ()
        self.seed: int | None = None
        self.row: dict[str, Any] | None = None
        self.edit_result: tuple[bool, str | None] | None = None

    def profile_status(self, profile: ProfileSettings) -> ProfileStatus:
        return self.status

    async def _write(self, run_id: str, case_id: str, kind: str = "generate") -> StageOutcome:
        case = self.runs_dir / run_id / case_id
        case.mkdir(parents=True)
        row = self.row or {"status": "ok", "deliverable_file": "final.png"}
        (case / "terminal.json").write_text(json.dumps(row), encoding="utf-8")
        (case / str(row.get("deliverable_file", "final.png"))).write_bytes(self.image)
        (case / "details.json").write_text(json.dumps({"verdict": None}), encoding="utf-8")
        if self.row is not None:
            return real_outcome(self.project, self.runs_dir.parent, run_id)
        relative = (case / "final.png").relative_to(self.project).as_posix()
        passed, label = self.passed, self.label
        if kind == "edit" and self.edit_result is not None:
            passed, label = self.edit_result
        return StageOutcome(
            run_id,
            0,
            passed,
            self.final_path_override or relative,
            hashlib.sha256(self.image).hexdigest(),
            label=label,
            reason_codes=self.reason_codes,
            status="ok",
            seed=self.seed,
        )

    async def generate(
        self, profile: ProfileSettings, *, run_id: str, case_id: str, prompt: str
    ) -> StageOutcome:
        self.calls.append(("generate", run_id, prompt))
        await self._wait(run_id)
        return await self._write(run_id, case_id)

    async def edit(
        self,
        profile: ProfileSettings,
        *,
        run_id: str,
        case_id: str,
        prompt: str,
        source: SourceRef,
        references: tuple[ReferenceRef, ...] = (),
        keep_unchanged: bool | None = None,
    ) -> StageOutcome:
        self.calls.append(("edit", run_id, prompt))
        self.restore_choices.append(keep_unchanged)
        self.sources.append(source)
        self.references.append(references)
        await self._wait(run_id)
        return await self._write(run_id, case_id, "edit")

    async def _wait(self, run_id: str) -> None:
        if self.gate is None:
            return
        try:
            await self.gate.wait()
        except asyncio.CancelledError:
            self.cancelled.append(run_id)
            raise

    async def cancel_all(self) -> None:
        self.cancel_all_calls += 1

    async def aclose(self) -> None:
        self.closed = True


class Served:
    def __init__(self, client: httpx.AsyncClient, manager: RunManager, backend: FakeBackend):
        self.client, self.manager, self.backend = client, manager, backend

    async def post(self, path: str, body: dict[str, Any], **headers: str) -> httpx.Response:
        return await self.client.post(path, content=json.dumps(body), headers=GOOD | headers)

    async def start(self, **body: Any) -> httpx.Response:
        payload = {"flow": "generation", "profile_id": "local-8gb", "prompt": "a red cup"} | body
        return await self.post("/api/runs", payload)

    async def generate_edit(self, **body: Any) -> httpx.Response:
        return await self.start(**({"flow": "generate_edit", "edit_prompt": "more"} | body))

    async def finish(self, run_id: str, *, timeout: float = 5.0) -> dict[str, Any]:
        async with asyncio.timeout(timeout):
            while True:
                view = (await self.client.get(f"/api/runs/{run_id}")).json()
                if view["state"] != "running":
                    finished: dict[str, Any] = view
                    return finished
                await asyncio.sleep(0.01)


@asynccontextmanager
async def served(
    tmp_path: Path,
    settings: UiSettings | None = None,
    window: WindowReading | None = None,
    **updates: Any,
) -> AsyncIterator[Served]:
    ui = settings or settings_with(**updates)
    root = tmp_path / ui.runs_subdir
    root.mkdir(parents=True)
    backend = FakeBackend(tmp_path, root / "runs")
    gate = PaidGate(lambda _paid: window, lifetime_seconds=ui.confirm_token_lifetime_seconds)
    (root / "runs").mkdir(exist_ok=True)
    manager = RunManager(ui, backend, gate, project_root=tmp_path, root=root)
    labels = LabelStore(root / "labels", root / "runs", max_note_characters=ui.max_note_characters)
    app = create_app(ui, manager, gate, labels, token=TOKEN)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        yield Served(client, manager, backend)


# --- guards ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_index_carries_a_nonce_csp_and_the_csrf_token(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        response = await ui.client.get("/")
        assert response.status_code == 200
        assert TOKEN in response.text and "{{" not in response.text
        policy = response.headers["content-security-policy"]
        nonce = policy.split("script-src 'nonce-")[1].split("'")[0]
        assert f'nonce="{nonce}"' in response.text
        assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
        assert response.headers["cache-control"] == "no-store"
        # The token is shown on the page only, never in an API reply.
        assert TOKEN not in (await ui.client.get("/api/profiles")).text


@pytest.mark.asyncio
async def test_a_foreign_host_is_refused_whatever_the_method(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        for host in ("evil.example.test", "127.0.0.1:1", "127.0.0.1", ""):
            for method in ("GET", "POST"):
                response = await ui.client.request(
                    method, "/api/profiles", headers=GOOD | {"host": host}
                )
                assert (response.status_code, response.json()) == (421, {"error": "host_refused"})


@pytest.mark.asyncio
async def test_a_state_changing_request_needs_origin_token_and_json(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        body = json.dumps({"flow": "generation", "profile_id": "local-8gb", "prompt": "x"})
        cases = [
            ({"Origin": "http://evil.example.test"}, 403, "origin_refused"),
            ({"Origin": ""}, 403, "origin_refused"),
            ({CSRF_HEADER: "wrong"}, 403, "csrf_refused"),
            ({CSRF_HEADER: ""}, 403, "csrf_refused"),
            ({"Content-Type": "text/plain"}, 415, "content_type_refused"),
            ({"Content-Type": "application/x-www-form-urlencoded"}, 415, "content_type_refused"),
        ]
        for override, status, code in cases:
            response = await ui.client.post("/api/runs", content=body, headers=GOOD | override)
            assert (response.status_code, response.json()["error"]) == (status, code)
        missing = {k: v for k, v in GOOD.items() if k != "Origin"}
        assert (await ui.client.post("/api/runs", content=body, headers=missing)).status_code == 403
        no_token = {k: v for k, v in GOOD.items() if k != CSRF_HEADER}
        assert (
            await ui.client.post("/api/runs", content=body, headers=no_token)
        ).status_code == 403
        assert ui.backend.calls == []


@pytest.mark.asyncio
async def test_cross_site_fetch_metadata_is_refused_even_for_a_read(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        for site in ("cross-site", "same-site"):
            response = await ui.client.get("/api/profiles", headers={"Sec-Fetch-Site": site})
            assert response.status_code == 403
        for site in ("same-origin", "none"):
            ok = await ui.client.get("/api/profiles", headers={"Sec-Fetch-Site": site})
            assert ok.status_code == 200


@pytest.mark.asyncio
async def test_there_is_no_docs_cors_or_options_surface(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        for path in ("/docs", "/redoc", "/openapi.json", "/api"):
            assert (await ui.client.get(path)).status_code == 404
        preflight = await ui.client.options(
            "/api/runs",
            headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST"},
        )
        assert "access-control-allow-origin" not in preflight.headers
        # A preflight is a state-changing method without the token: refused by the guard.
        assert preflight.status_code in {403, 404, 405}
        assert set(preflight.json()) == {"error"}


@pytest.mark.asyncio
async def test_a_body_over_the_limit_is_refused_declared_or_streamed(tmp_path: Path) -> None:
    async with served(tmp_path, max_request_bytes=2_000) as ui:
        big = json.dumps({"flow": "generation", "profile_id": "local-8gb", "prompt": "a" * 3_000})
        declared = await ui.client.post("/api/runs", content=big, headers=GOOD)
        assert (declared.status_code, declared.json()["error"]) == (413, "request_too_large")

        async def chunks() -> AsyncIterator[bytes]:
            for _ in range(5):
                yield b" " * 600

        streamed = await ui.client.post("/api/runs", content=chunks(), headers=GOOD)
        assert (streamed.status_code, streamed.json()["error"]) == (413, "request_too_large")
        assert ui.backend.calls == []
        invalid = await ui.client.post(
            "/api/runs", content=b"{}", headers=GOOD | {"Content-Length": "12x"}
        )
        assert invalid.status_code in {400, 413}


@pytest.mark.asyncio
async def test_a_malformed_or_unexpected_body_is_a_fixed_400(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        for raw in (b"not json", b"[]", b'{"flow":"generation","extra":1}', b"\xff\xfe"):
            response = await ui.client.post("/api/runs", content=raw, headers=GOOD)
            assert (response.status_code, response.json()) == (400, {"error": "request_invalid"})


@pytest.mark.asyncio
async def test_ids_in_a_url_never_reach_a_path(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        for path in (
            "/api/runs/..%2Fflows",
            "/api/runs/%2e%2e",
            "/api/runs/UI-X",
            "/api/stages/..%2Fx/images/0",
            "/api/stages/ui-x/images/abc",
            "/api/stages/ui-x/images/-1",
            "/api/labels/..%2Fx/case-1",
            "/api/labels/ui-x/..%2Fx",
        ):
            response = await ui.client.get(path)
            assert response.status_code == 404, path
            assert set(response.json()) == {"error"}


# --- flows -------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_generation_flow_runs_the_backend_and_records_no_prompt_text(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        response = await ui.start(prompt="a very private prompt")
        assert response.status_code == 202
        run_id = response.json()["run_id"]
        view = await ui.finish(run_id)
        assert view["state"] == "completed" and view["flow"] == "generation"
        assert ui.backend.calls == [("generate", run_id, "a very private prompt")]
        (stage,) = view["stages"]
        assert stage["passed"] is True
        assert stage["images"] == [{"name": "final.png", "role": "delivered", "passed": True}]
        assert (view["outcome"], stage["outcome"]) == ("passed", "passed")
        assert stage["terminal"] == {"status": "ok", "deliverable_file": "final.png"}
        # A generation stage has no details document of its own and no job record here: no slots.
        assert stage["details"] is None
        record = (ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8")
        assert "private prompt" not in record and "prompt_sha256" in record
        listing = (await ui.client.get("/api/runs")).json()["runs"]
        assert [row["run_id"] for row in listing] == [run_id]


def bind_stage_job(case: Path, job_id: str) -> None:
    terminal_path = case / "terminal.json"
    terminal = json.loads(terminal_path.read_bytes())
    terminal["job_id"] = job_id
    terminal_path.write_text(json.dumps(terminal), encoding="utf-8")
    (case / "job.json").write_text(json.dumps({"job_id": job_id}), encoding="utf-8")


@pytest.mark.asyncio
async def test_a_stored_rewritten_prompt_text_shows_on_its_stage_and_nowhere_else(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start(prompt="a red cup")).json()["run_id"]
        before = (await ui.finish(run_id))["stages"][0]
        bind_stage_job(ui.manager.runs_dir / run_id / CASE_ID, "gen-" + "a" * 24)
        assert before["prompt_text"] is None  # nothing was copied: nothing is invented
        store = PromptTextStore(ui.manager.root)
        assert store.write(
            run_id,
            CASE_ID,
            job_id="gen-" + "a" * 24,
            generator_prompt="ZQX rewritten text",
            enhanced_prompt=None,
        )
        view = (await ui.client.get(f"/api/runs/{run_id}")).json()
        assert view["stages"][0]["prompt_text"] == {
            "generator_prompt": "ZQX rewritten text",
            "enhanced_prompt": None,
        }
        # The run list, the flow record and the label store never carry the text.
        assert "ZQX" not in (await ui.client.get("/api/runs")).text
        record = (ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8")
        assert "ZQX" not in record
        labelled = await ui.post(
            "/api/labels",
            {
                "run_id": run_id,
                "case_id": CASE_ID,
                "verdict": "pass",
                "criteria": {},
                "note": "ok",
            },
        )
        assert labelled.status_code == 201
        assert "ZQX" not in (await ui.client.get(f"/api/labels/{run_id}/{CASE_ID}")).text
        for path in (ui.manager.root / "labels").rglob("*"):
            assert path.is_dir() or b"ZQX" not in path.read_bytes()


@pytest.mark.asyncio
async def test_the_page_names_the_not_available_case_for_the_rewritten_text(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        page = (await ui.client.get("/")).text
        assert "Rewritten prompt text: not available" in page
        assert "t.generator_prompt" in page and "t.enhanced_prompt" in page


@pytest.mark.asyncio
async def test_the_edit_flow_stores_the_upload_and_passes_its_digest(tmp_path: Path) -> None:
    source = png(5, 5, 99)
    async with served(tmp_path) as ui:
        response = await ui.start(
            flow="edit", prompt="add a cup", image_base64=base64.b64encode(source).decode()
        )
        assert response.status_code == 202
        view = await ui.finish(response.json()["run_id"])
        assert view["state"] == "completed"
        (ref,) = ui.backend.sources
        assert ref.sha256 == hashlib.sha256(source).hexdigest() and ref.media_type == "image/png"
        stored = tmp_path / ref.path
        assert stored.read_bytes() == source
        assert stored.parent.parent.name == "uploads"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"flow": "edit"}, 422, "upload_missing"),
        ({"flow": "edit", "image_base64": "!!!notbase64"}, 422, "upload_invalid"),
        (
            {"flow": "edit", "image_base64": base64.b64encode(b"GIF89a-not-an-image").decode()},
            422,
            "upload_invalid",
        ),
        (
            {"flow": "generation", "image_base64": base64.b64encode(png()).decode()},
            422,
            "upload_not_accepted",
        ),
        ({"flow": "export"}, 422, "flow_not_offered"),
        ({"flow": 5}, 422, "flow_not_offered"),
        ({"profile_id": "nope"}, 404, "profile_unknown"),
        ({"profile_id": "../x"}, 404, "profile_unknown"),
        ({"prompt": ""}, 422, "prompt_invalid"),
        ({"prompt": "   "}, 422, "prompt_invalid"),
        ({"prompt": "x" * 5000}, 422, "prompt_invalid"),
        ({"prompt": "nul\x00"}, 422, "prompt_invalid"),
        ({"prompt": 5}, 422, "prompt_invalid"),
    ],
)
async def test_an_invalid_run_request_is_refused_before_any_work(
    tmp_path: Path, body: dict[str, Any], status: int, code: str
) -> None:
    async with served(tmp_path) as ui:
        response = await ui.start(**body)
        assert (response.status_code, response.json()["error"]) == (status, code)
        assert ui.backend.calls == [] and ui.manager.active == 0
        assert list((ui.manager.root / "flows").iterdir()) == []


@pytest.mark.asyncio
async def test_upload_size_and_pixel_bounds_are_settings(tmp_path: Path) -> None:
    data = png(40, 40)
    encoded = base64.b64encode(data).decode()
    async with served(tmp_path, max_upload_bytes=len(data) - 1, max_request_bytes=100_000) as ui:
        response = await ui.start(flow="edit", image_base64=encoded)
        assert (response.status_code, response.json()["error"]) == (413, "upload_too_large")
    async with served(tmp_path / "p", max_upload_pixels=1_599, max_request_bytes=100_000) as ui:
        response = await ui.start(flow="edit", image_base64=encoded)
        assert (response.status_code, response.json()["error"]) == (422, "upload_invalid")
    async with served(tmp_path / "ok", max_upload_bytes=len(data), max_upload_pixels=1_600) as ui:
        assert (await ui.start(flow="edit", image_base64=encoded)).status_code == 202


@pytest.mark.asyncio
async def test_generate_then_edit_edits_the_digest_checked_generated_bytes(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        response = await ui.start(
            flow="generate_edit", prompt="a cup then more cups", edit_prompt="add a second cup"
        )
        run_id = response.json()["run_id"]
        view = await ui.finish(run_id)
        assert view["state"] == "completed"
        generation, edit = view["stages"]
        assert generation["run_id"] == f"{run_id}-g" and edit["run_id"] == f"{run_id}-e"
        assert edit["parent_run_id"] == generation["run_id"]
        digest = hashlib.sha256(ui.backend.image).hexdigest()
        assert edit["source_sha256"] == digest
        (ref,) = ui.backend.sources
        assert ref.sha256 == digest and (tmp_path / ref.path).read_bytes() == ui.backend.image
        assert [call[0] for call in ui.backend.calls] == ["generate", "edit"]
        # The label target of each stage is its own run directory.
        assert (ui.manager.runs_dir / generation["run_id"] / CASE_ID / "terminal.json").is_file()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("passed", "label", "expected"),
    [
        (True, None, "passed"),
        (True, "passed", "passed"),
        (False, "unverified", "unverified"),
        (False, "not_met", "not_met"),
        (False, "awaiting_review", "awaiting_review"),
        (False, "not_edited", "not_edited"),
        (False, None, "not_passed"),
        (False, "some_new_label", "unknown"),
        # A label outside the token grammar is kept as ``unrecognised``: never read as no label,
        # so the verified flag alone cannot make it a pass (reviewer probe: "Passed-v2").
        (False, "Not A Token!", "unknown"),
        (True, "Passed-v2", "unknown"),
        (True, "PASSED", "unknown"),
        (True, "x" * 200, "unknown"),
        # A label and the verified flag that disagree are never read as a pass.
        (True, "unverified", "unknown"),
        (False, "passed", "unknown"),
    ],
)
async def test_every_terminal_display_follows_the_stage_result_never_the_lifecycle_word(
    tmp_path: Path, passed: bool, label: str | None, expected: str
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.passed, ui.backend.label = passed, label
        ui.backend.reason_codes = ("ledger_untrusted",)
        run_id = (await ui.start()).json()["run_id"]
        view = await ui.finish(run_id)
        (stage,) = view["stages"]
        # The lifecycle word stays ``completed`` (compatible); the result is its own field.
        assert view["state"] == "completed"
        assert (view["outcome"], stage["outcome"]) == (expected, expected)
        assert (view["outcome"] == "passed") == (passed and label in {None, "passed"})
        assert view["summary"].startswith(f"generation stage: {expected}")
        assert stage["reason_codes"] == ["ledger_untrusted"]
        # Only the delivered image of a verified pass is flagged as passed.
        assert [image["passed"] for image in stage["images"]] == [expected == "passed"]
        listing = (await ui.client.get("/api/runs")).json()["runs"]
        assert [row["outcome"] for row in listing] == [expected]
        stored = json.loads((ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8"))
        assert "outcome" not in stored  # computed on read, never persisted as a second truth


@pytest.mark.asyncio
async def test_the_live_smoke_1_terminal_row_replays_as_unverified_with_its_seed(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.row = json.loads(LIVE1_ROW.read_text("utf-8"))
        run_id = (await ui.start(prompt="Cô gái mặc áo dài đỏ, không đội nón lá")).json()["run_id"]
        view = await ui.finish(run_id)
        (stage,) = view["stages"]
        assert (view["state"], view["outcome"]) == ("completed", "unverified")
        assert stage["label"] == "unverified" and stage["passed"] is False
        assert stage["status"] == "completed_unverified" and stage["seed"] == 182
        assert stage["reason_codes"] == [
            "ledger_not_trusted_original",
            "verification_failed_ledger_untrusted",
            "capped_ledger_untrusted",
            "ledger_untrusted",
        ]
        assert "unverified" in view["summary"] and "completed" not in view["summary"]
        assert stage["final_sha256"] is None
        # The service did return a file, but the view never calls it a pass.
        assert stage["images"] == [
            {"name": "deliverable.png", "role": "delivered", "passed": False}
        ]


@pytest.mark.asyncio
async def test_a_generate_then_edit_run_reads_the_edit_stage_when_it_ran(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        ui.backend.passed, ui.backend.label = True, "passed"
        ui.backend.edit_result = (False, "not_met")
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert [stage["outcome"] for stage in view["stages"]] == ["passed", "not_met"]
        assert (view["state"], view["outcome"]) == ("completed", "not_met")
        assert view["summary"] == "generation stage: passed; edit stage: not_met"
        ui.backend.edit_result = (True, "passed")
        again = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert again["outcome"] == "passed"


@pytest.mark.asyncio
async def test_a_failed_or_cancelled_run_keeps_its_lifecycle_word_as_the_outcome(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:

        async def refuse(*_args: Any, **_kwargs: Any) -> StageOutcome:
            raise RunRefusedError("upload_missing", 422)

        ui.backend.generate = refuse  # type: ignore[method-assign]
        failed = await ui.finish((await ui.start()).json()["run_id"])
        assert (failed["state"], failed["outcome"]) == ("failed", "failed")
        assert failed["summary"] == "run failed (upload_missing)"
    async with served(tmp_path / "second") as ui:
        ui.backend.gate = asyncio.Event()
        run_id = (await ui.start()).json()["run_id"]
        await asyncio.sleep(0.05)
        reply = await ui.post(f"/api/runs/{run_id}/cancel", {})
        assert reply.json()["outcome"] in {"cancelled", "running"}
        view = await ui.finish(run_id)
        assert (view["state"], view["outcome"]) == ("cancelled", "cancelled")
        assert view["stages"][0]["outcome"] == "cancelled"


@pytest.mark.asyncio
async def test_an_older_stored_record_without_a_label_never_reads_as_a_pass(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        flows = ui.manager.root / "flows"
        base = {
            "schema": "r3-test-ui-flow/1",
            "flow": "generation",
            "profile_id": "local-8gb",
            "state": "completed",
            "error_code": None,
        }
        cases = {
            "ui-20260101t000000-aaaaaa": ({"kind": "generation", "state": "finished"}, "unknown"),
            "ui-20260101t000000-bbbbbb": (
                {"kind": "generation", "state": "finished", "passed": False},
                "not_passed",
            ),
            "ui-20260101t000000-cccccc": (
                {"kind": "generation", "state": "finished", "passed": True},
                "passed",
            ),
        }
        for run_id, (stage, _expected) in cases.items():
            document = base | {"run_id": run_id, "stages": [stage]}
            (flows / f"{run_id}.json").write_text(json.dumps(document), encoding="utf-8")
        for run_id, (_stage, expected) in cases.items():
            assert ui.manager.view(run_id)["outcome"] == expected
        empty = base | {"run_id": "ui-20260101t000000-dddddd", "stages": []}
        (flows / "ui-20260101t000000-dddddd.json").write_text(json.dumps(empty), encoding="utf-8")
        assert ui.manager.view("ui-20260101t000000-dddddd")["outcome"] == "unknown"


def test_the_page_prints_the_result_fields_and_never_the_lifecycle_word_alone() -> None:
    page = (ROOT / "src/image_correction/test_ui/page.html").read_text(encoding="utf-8")
    # The list, the detail headline and every stage legend carry the server's outcome.
    assert "[run.flow, run.profile_id, run.outcome, run.state]" in page
    assert 'kv("result", run.outcome)' in page and 'kv("summary", run.summary)' in page
    assert 'stage.kind + ": " + stage.outcome' in page
    assert 'kv("seed used", stage.seed)' in page and 'kv("label", stage.label)' in page
    assert 'kv("state", run.state)' not in page
    # A non-pass image is never captioned as the delivered result; the flag comes from the API.
    assert "returned by the service, NOT a pass" in page and "image.passed" in page
    assert 'image.role === "delivered" ? "DELIVERED' not in page
    assert '"completed"' not in page


@pytest.mark.asyncio
@pytest.mark.parametrize("label", ["unverified", "not_met", "future_label", "Passed", 1])
async def test_generate_then_edit_requires_a_consistent_generation_verdict(
    tmp_path: Path, label: object
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.row = {
            "status": "completed",
            "pipeline_passed": True,
            "deliverable_file": "final.png",
            "deliverable_sha256": hashlib.sha256(ui.backend.image).hexdigest(),
            "deliverable_label": label,
        }
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        generation, edit = view["stages"]
        assert generation["outcome"] == view["outcome"] == "unknown"
        assert edit["state"] == "skipped" and edit["reason"] == "no_pass"
        assert [call[0] for call in ui.backend.calls] == ["generate"]
        assert not ui.backend.sources


@pytest.mark.asyncio
async def test_generate_then_edit_skips_the_edit_when_the_generation_did_not_pass(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.passed = False
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert view["state"] == "completed"
        assert view["stages"][1] == {
            "kind": "edit",
            "state": "skipped",
            "reason": "no_pass",
            "outcome": "not_run",
            "note": "not run (generation not passed)",
        }
        # The flow reads what the generation stage says (it did not pass), never "completed".
        assert (view["state"], view["outcome"]) == ("completed", "not_passed")
        assert "edit not run (generation not passed)" in view["summary"]
        assert [call[0] for call in ui.backend.calls] == ["generate"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["../outside.png", "runs/test-ui/runs/absent/case-1/x.png"])
async def test_generate_then_edit_refuses_an_unreadable_or_escaping_generated_path(
    tmp_path: Path, path: str
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.final_path_override = path
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert view["state"] == "failed" and view["error_code"] in {
            "path_refused",
            "generated_image_unreadable",
        }
        assert [call[0] for call in ui.backend.calls] == ["generate"]


@pytest.mark.asyncio
async def test_generate_then_edit_refuses_bytes_that_changed_after_the_report(
    tmp_path: Path,
) -> None:
    class Tampering(FakeBackend):
        async def generate(self, profile: Any, *, run_id: str, case_id: str, prompt: str) -> Any:
            outcome = await super().generate(profile, run_id=run_id, case_id=case_id, prompt=prompt)
            (self.project / str(outcome.final_path)).write_bytes(png(9, 9, 1))
            return outcome

    async with served(tmp_path) as ui:
        ui.manager._backend = Tampering(tmp_path, ui.manager.runs_dir)
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert (view["state"], view["error_code"]) == ("failed", "generated_image_changed")


@pytest.mark.asyncio
async def test_a_backend_error_is_one_fixed_code_without_its_text(tmp_path: Path) -> None:
    class Failing(FakeBackend):
        async def generate(self, profile: Any, *, run_id: str, case_id: str, prompt: str) -> Any:
            raise RuntimeError("SECRET /home/x/path leaked text")

    async with served(tmp_path) as ui:
        ui.manager._backend = Failing(tmp_path, ui.manager.runs_dir)
        view = await ui.finish((await ui.start()).json()["run_id"])
        assert (view["state"], view["error_code"]) == ("failed", "run_failed")
        assert "SECRET" not in json.dumps(view)


# --- concurrency and lifecycle -----------------------------------------------------------


@pytest.mark.asyncio
async def test_runs_beyond_the_cap_are_refused_429_and_the_slot_is_reusable(
    tmp_path: Path,
) -> None:
    async with served(tmp_path, max_concurrent_runs=1) as ui:
        ui.backend.gate = asyncio.Event()
        first = (await ui.start()).json()["run_id"]
        refused = await ui.start()
        assert (refused.status_code, refused.json()["error"]) == (429, "too_many_runs")
        ui.backend.gate.set()
        await ui.finish(first)
        assert (await ui.start()).status_code == 202


@pytest.mark.asyncio
async def test_two_overlapping_runs_both_run_when_the_cap_allows_it(tmp_path: Path) -> None:
    async with served(tmp_path, max_concurrent_runs=2) as ui:
        ui.backend.gate = asyncio.Event()
        ids = [(await ui.start(prompt=f"p{n}")).json()["run_id"] for n in range(2)]
        assert ids[0] != ids[1] and ui.manager.active == 2
        assert (await ui.start()).status_code == 429
        ui.backend.gate.set()
        views = [await ui.finish(run_id) for run_id in ids]
        assert [v["state"] for v in views] == ["completed", "completed"]
        assert {call[1] for call in ui.backend.calls} == set(ids)
        assert all((ui.manager.runs_dir / run_id).is_dir() for run_id in ids)


@pytest.mark.asyncio
async def test_cancel_stops_the_backend_work_and_records_cancelled(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        ui.backend.gate = asyncio.Event()
        run_id = (await ui.start()).json()["run_id"]
        await asyncio.sleep(0)
        response = await ui.post(f"/api/runs/{run_id}/cancel", {})
        assert response.status_code == 202
        view = await ui.finish(run_id)
        assert view["state"] == "cancelled" and view["stages"][0]["state"] == "cancelled"
        assert ui.backend.cancelled == [run_id] and ui.manager.active == 0
        assert (await ui.post("/api/runs/ui-unknown/cancel", {})).status_code == 404


@pytest.mark.asyncio
async def test_shutdown_cancels_every_run_cancels_remote_jobs_and_closes_the_backend(
    tmp_path: Path,
) -> None:
    async with served(tmp_path, max_concurrent_runs=2) as ui:
        ui.backend.gate = asyncio.Event()
        ids = [(await ui.start()).json()["run_id"] for _ in range(2)]
        await asyncio.sleep(0)
        manager, backend = ui.manager, ui.backend
    assert sorted(backend.cancelled) == sorted(ids)
    assert backend.cancel_all_calls == 1 and backend.closed
    assert manager.active == 0
    pending = [t for t in asyncio.all_tasks() if t.get_name().startswith("test-ui-")]
    assert pending == []
    with pytest.raises(RunRefusedError) as caught:
        await manager.start(
            flow="generation", profile_id="local-8gb", prompt="late", upload=None, token=None
        )
    assert (caught.value.code, caught.value.status) == ("ui_shutting_down", 503)


@pytest.mark.asyncio
async def test_the_backend_is_closed_even_when_cancelling_remote_jobs_fails(
    tmp_path: Path,
) -> None:
    class Broken(FakeBackend):
        async def cancel_all(self) -> None:
            raise RuntimeError("remote down")

    async with served(tmp_path) as ui:
        broken = Broken(tmp_path, ui.manager.runs_dir)
        ui.manager._backend = broken
        with pytest.raises(RuntimeError):
            await ui.manager.shutdown()
        assert broken.closed
        ui.manager._backend = ui.backend


# --- paid gate over HTTP -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_shipped_haiku_profile_is_refused_at_the_gate_and_at_the_run(
    tmp_path: Path,
) -> None:
    # Decision 755: the shipped entry offers generation only; a window covering no offered flow
    # issues no token, and a run without one is refused.
    async with served(tmp_path, window=WindowReading(0, 100, frozenset({"edit"}))) as ui:
        gate = await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})
        assert (gate.status_code, gate.json()["error"]) == (403, "paid_flow_not_granted")
        run = await ui.start(profile_id="haiku-primary-arm")
        assert (run.status_code, run.json()["error"]) == (403, "paid_token_invalid")
        free = await ui.post("/api/paid-gate", {"profile_id": "local-8gb"})
        assert free.json()["error"] == "profile_not_paid"
        assert ui.backend.calls == []


@pytest.mark.asyncio
async def test_a_granted_paid_profile_runs_once_per_token_and_releases_its_allowance(
    tmp_path: Path,
) -> None:
    ui_settings = granted(settings_with())
    async with served(tmp_path, ui_settings, WindowReading(0, 60, ALL_FLOWS)) as ui:
        token = (await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})).json()[
            "confirm_token"
        ]
        run = await ui.start(profile_id="haiku-primary-arm", confirm_token=token)
        assert run.status_code == 202
        await ui.finish(run.json()["run_id"])
        replay = await ui.start(profile_id="haiku-primary-arm", confirm_token=token)
        assert (replay.status_code, replay.json()["error"]) == (403, "paid_token_invalid")
        # A token issued for the paid profile spends nothing on the free one and vice versa.
        again = (await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})).json()
        other = await ui.start(profile_id="local-8gb", confirm_token=again["confirm_token"])
        assert other.status_code == 202
        assert ui.manager._gate.reserved_runs == 0


@pytest.mark.asyncio
async def test_a_failed_paid_admission_keeps_no_reservation(tmp_path: Path) -> None:
    ui_settings = granted(settings_with())
    async with served(tmp_path, ui_settings, WindowReading(0, 60, ALL_FLOWS)) as ui:
        token = (await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})).json()[
            "confirm_token"
        ]
        bad = await ui.start(profile_id="haiku-primary-arm", confirm_token=token, prompt="")
        assert bad.status_code == 422
        # Refused before the gate: the token is still valid and nothing is held.
        assert ui.manager._gate.reserved_runs == 0
        ok = await ui.start(profile_id="haiku-primary-arm", confirm_token=token)
        assert ok.status_code == 202


# --- labels and images over HTTP ---------------------------------------------------------


@pytest.mark.asyncio
async def test_labels_are_stored_per_stage_run_and_read_back(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start()).json()["run_id"]
        await ui.finish(run_id)
        body = {
            "run_id": run_id,
            "case_id": CASE_ID,
            "verdict": "pass",
            "criteria": {"T4": "pass"},
            "note": "looks right",
        }
        assert (await ui.post("/api/labels", body)).json() == {"ordinal": 1}
        assert (await ui.post("/api/labels", body | {"verdict": "fail"})).json() == {"ordinal": 2}
        label = (await ui.client.get(f"/api/labels/{run_id}/{CASE_ID}")).json()["label"]
        assert label["verdict"] == "fail" and label["ordinal"] == 2
        refused = await ui.post("/api/labels", body | {"verdict": "great"})
        assert (refused.status_code, refused.json()["error"]) == (409, "label_verdict_invalid")
        unknown = await ui.post("/api/labels", body | {"run_id": "ui-other"})
        assert unknown.json()["error"] == "label_case_unknown"
        stray = await ui.post("/api/labels", body | {"extra": 1})
        assert stray.json()["error"] == "request_invalid"


@pytest.mark.asyncio
async def test_a_note_with_a_lone_surrogate_is_refused_not_stored(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start()).json()["run_id"]
        await ui.finish(run_id)
        raw = (
            f'{{"run_id":"{run_id}","case_id":"case-1","verdict":"pass","criteria":{{}},'
            '"note":"a\\ud800b"}'
        )
        refused = await ui.client.post("/api/labels", content=raw, headers=GOOD)
        assert (refused.status_code, refused.json()["error"]) == (409, "label_note_invalid")
        assert not (ui.manager.root / "labels" / run_id).exists()


@pytest.mark.asyncio
async def test_a_stored_text_with_a_lone_surrogate_is_served_not_a_500(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start()).json()["run_id"]
        await ui.finish(run_id)
        bind_stage_job(ui.manager.runs_dir / run_id / CASE_ID, "gen-" + "a" * 24)
        text = "held \ud800 text"
        assert PromptTextStore(ui.manager.root).write(
            run_id, CASE_ID, job_id="gen-" + "a" * 24, generator_prompt=text, enhanced_prompt=None
        )
        response = await ui.client.get(f"/api/runs/{run_id}")
        assert response.status_code == 200
        assert response.json()["stages"][0]["prompt_text"]["generator_prompt"] == text


# --- fix round 1: flow inputs and results (C1) -------------------------------------------


@pytest.mark.asyncio
async def test_generate_then_edit_sends_each_stage_its_own_instruction(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        started = await ui.generate_edit(prompt="a red cup", edit_prompt="add a saucer")
        assert started.status_code == 202
        run_id = started.json()["run_id"]
        view = await ui.finish(run_id)
        assert view["state"] == "completed"
        assert [(call[0], call[2]) for call in ui.backend.calls] == [
            ("generate", "a red cup"),
            ("edit", "add a saucer"),
        ]
        assert view["prompt_sha256"] == hashlib.sha256(b"a red cup").hexdigest()
        assert view["edit_prompt_sha256"] == hashlib.sha256(b"add a saucer").hexdigest()
        assert view["edit_prompt_characters"] == len("add a saucer")
        record = (ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8")
        assert "saucer" not in record  # digests only: the text is never stored in the record


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"flow": "generate_edit"}, "edit_prompt_invalid"),
        ({"flow": "generate_edit", "edit_prompt": ""}, "edit_prompt_invalid"),
        ({"flow": "generate_edit", "edit_prompt": "   "}, "edit_prompt_invalid"),
        ({"flow": "generate_edit", "edit_prompt": 5}, "edit_prompt_invalid"),
        ({"flow": "generate_edit", "edit_prompt": "x" * 5000}, "edit_prompt_invalid"),
        ({"flow": "generate_edit", "edit_prompt": "a\x00b"}, "edit_prompt_invalid"),
        ({"flow": "generation", "edit_prompt": "more"}, "edit_prompt_not_accepted"),
    ],
)
async def test_the_edit_instruction_is_required_for_generate_edit_and_only_there(
    tmp_path: Path, body: dict[str, Any], code: str
) -> None:
    async with served(tmp_path) as ui:
        response = await ui.start(**body)
        assert (response.status_code, response.json()["error"]) == (422, code)
        assert ui.backend.calls == [] and list((ui.manager.root / "flows").iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["prompt", "edit_prompt"])
async def test_a_typed_text_with_a_lone_surrogate_is_refused(tmp_path: Path, field: str) -> None:
    async with served(tmp_path) as ui:
        body = {"flow": "generate_edit", "profile_id": "local-8gb"}
        body |= {"prompt": "a", "edit_prompt": "b", field: "x\ud800y"}
        # ``json.dumps`` writes the lone surrogate as the ``\ud800`` escape a client may send.
        raw = json.dumps(body)
        assert "\\ud800" in raw
        response = await ui.client.post("/api/runs", content=raw, headers=GOOD)
        expected = "prompt_invalid" if field == "prompt" else "edit_prompt_invalid"
        assert (response.status_code, response.json()["error"]) == (422, expected)
        assert ui.backend.calls == []


class GenerationEvidence(FakeBackend):
    """Writes the job record, timing and terminal row a generation driver run leaves."""

    async def generate(
        self, profile: ProfileSettings, *, run_id: str, case_id: str, prompt: str
    ) -> StageOutcome:
        outcome = await super().generate(profile, run_id=run_id, case_id=case_id, prompt=prompt)
        case = self.runs_dir / run_id / case_id
        (case / "details.json").unlink()
        (case / "candidates").mkdir()
        (case / "candidates" / "candidate-0.png").write_bytes(png(shade=5))
        record = {
            "state": "completed",
            "reason_code": None,
            "record": {
                "ranking": [
                    {
                        "candidate_index": 0,
                        "mandatory_total": 3,
                        "mandatory_satisfied": 3,
                        "unverifiable_count": 0,
                        "violated_count": 0,
                    }
                ],
                "result": {"selected_candidate": 0, "passed": True, "status": "completed"},
                "ledger_sha256": "a" * 64,
                "timeline": [{"stage": "generate", "seconds": 1.5}],
                "reference_send": {"sent": 2},
                "planner": {"provider": "local"},
            },
        }
        (case / "job.json").write_text(json.dumps(record), encoding="utf-8")
        (case / "timing.json").write_text(json.dumps({"driver_wall_seconds": 9.0}), "utf-8")
        return outcome


@pytest.mark.asyncio
async def test_a_generation_stage_shows_the_verdict_requirements_and_timings(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        ui.manager._backend = GenerationEvidence(tmp_path, ui.manager.runs_dir)
        view = await ui.finish((await ui.start()).json()["run_id"])
        (stage,) = view["stages"]
        details = stage["details"]
        assert details["source"] == "job_record"
        assert details["verdict"]["outcome"] == "pass"
        assert details["requirements"]["mandatory_total"] == 3
        assert details["requirements"]["ledger_sha256"] == "a" * 64
        assert details["requirements"]["list"] is None  # not exposed by the service
        assert details["preservation"] is None
        assert details["references"]["sent"] == {"sent": 2}
        assert details["stage_timings"]["driver_wall_seconds"] == 9.0
        assert details["stage_timings"]["timeline"] == [{"stage": "generate", "seconds": 1.5}]


@pytest.mark.asyncio
async def test_selected_plan_details_travel_from_the_service_through_the_driver_to_the_ui(
    tmp_path: Path,
) -> None:
    from scripts.r3_e2e import test_ui_serve as serve
    from tests.unit.generation_acceptance_doubles import PROMPT_TAGS, tags_ledger
    from tests.unit.generation_pipeline_doubles import make_service

    class AsgiGeneration(FakeBackend):
        """Real generation routes, client, driver and UI with labelled scripted model stages."""

        async def generate(
            self, profile: ProfileSettings, *, run_id: str, case_id: str, prompt: str
        ) -> StageOutcome:
            service, _, _ = make_service(tmp_path / "model-double")
            client = adapter(httpx.ASGITransport(app=real_app(service)))
            driver = serve.load_driver()
            backend = serve.DriverBackend(
                settings_with(), ProjectPaths(tmp_path), driver, root=ui.manager.root
            )
            document = serve.generation_plan_document(
                driver,
                profile,
                case_id=case_id,
                prompt=prompt,
                output_root=backend._runs_root,
                # A labelled double: the scripted service holds no runtime profile to derive from.
                allow_cloud=profile.allow_cloud,
            )
            tracked = serve.TrackedGeneration(client)

            async def settle(_seconds: float) -> None:
                await service.wait_idle()

            try:
                await client.start()
                code, _ = await driver.run_plan(
                    driver.parse_plan(document),
                    paths=ProjectPaths(tmp_path),
                    service=tracked,
                    claude=None,
                    run_id=run_id,
                    environment={},
                    plan_sha256=serve.plan_sha256(document),
                    sleep=settle,
                )
                await backend._store_prompt_text(run_id, case_id, tracked)
                outcome = backend._outcome(run_id, case_id, code)
                assert isinstance(outcome, StageOutcome)
                return outcome
            finally:
                await client.aclose()
                await service.aclose()

        async def edit(
            self,
            profile: ProfileSettings,
            *,
            run_id: str,
            case_id: str,
            prompt: str,
            source: SourceRef,
        ) -> StageOutcome:
            outcome = await super().edit(
                profile, run_id=run_id, case_id=case_id, prompt=prompt, source=source
            )
            path = self.runs_dir / run_id / case_id / "details.json"
            path.write_text(
                json.dumps(
                    {"requirements": [{"id": "edit-r1", "text": "Add cup", "status": "satisfied"}]}
                ),
                encoding="utf-8",
            )
            return outcome

    async with served(tmp_path) as ui:
        backend = AsgiGeneration(tmp_path, ui.manager.runs_dir)
        ui.manager._backend = backend
        response = await ui.start(flow="generate_edit", prompt=PROMPT_TAGS, edit_prompt="Add cup")
        assert response.status_code == 202
        generation, edit = (await ui.finish(response.json()["run_id"]))["stages"]
        assert generation["outcome"] == edit["outcome"] == "passed"
        assert any(image["role"] == "delivered" for image in generation["images"])
        assert any(image["role"] == "delivered" for image in edit["images"])
        requirements = generation["details"]["requirements"]
        ledger = tags_ledger()[1]
        assert [row["id"] for row in requirements["list"]] == [
            row.id for row in ledger.requirements
        ]
        assert {row["text"] for row in requirements["list"] if row["folded_carrier"]} == {"spoon"}
        assert all(
            "verdict" not in row if row["folded_carrier"] else row["verdict"] == "met"
            for row in requirements["list"]
        )
        assert requirements["verdicts"]["available"] is True
        assert requirements["verdicts"]["new_issues"] == []
        assert edit["details"]["requirements"][0]["id"] == "edit-r1"
        assert edit["prompt_text"] is None
        page = (await ui.client.get("/")).text
        assert "not independently checked" in page and "Full planner list" in page


@pytest.mark.asyncio
async def test_only_the_delivered_image_is_marked_delivered(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        ui.manager._backend = GenerationEvidence(tmp_path, ui.manager.runs_dir)
        view = await ui.finish((await ui.start()).json()["run_id"])
        images = view["stages"][0]["images"]
        assert {item["name"]: item["role"] for item in images} == {
            "candidate-0.png": "candidate",
            "final.png": "delivered",
        }
        # A stage whose terminal row names no deliverable marks none.
        stage_dir = ui.manager.runs_dir / view["stages"][0]["run_id"] / CASE_ID
        (stage_dir / "terminal.json").write_text(json.dumps({"status": "ok"}), encoding="utf-8")
        again = (await ui.client.get(f"/api/runs/{view['run_id']}")).json()
        assert {item["role"] for item in again["stages"][0]["images"]} == {"candidate", "other"}


def test_the_page_marks_the_delivered_image_and_keeps_failures_visible() -> None:
    page = (ROOT / "src/image_correction/test_ui/page.html").read_text(encoding="utf-8")
    assert "DELIVERED image" in page and "candidate (not the delivered image)" in page
    assert 'id="editPrompt"' in page and "body.edit_prompt" in page
    # Poll and cancel are guarded: a failed fetch shows a message instead of a rejection.
    assert "async function cancelRun" in page and "catch (e) { showError(e); }" in page
    assert "catch (e) { showError(e); poll(runId); }" in page
    assert "showRun(run.run_id).catch(showError)" in page
    # A body that is not JSON is a fixed error, and the confirm token survives a refused start.
    assert "response_not_json" in page
    started = page.index("const run = await api")
    assert started < page.index("confirmToken = null;", started)


# --- fix round 1: derived paid surface, readiness, restart (C2, C6) ----------------------


@pytest.mark.asyncio
async def test_a_run_whose_runtime_profile_can_spend_is_refused_unless_the_entry_declares_it(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.status = ProfileStatus(None, frozenset({"claude"}))
        refused = await ui.start()  # the free entry: its ``paid`` block is null
        assert (refused.status_code, refused.json()["error"]) == (403, "paid_surface_undeclared")
        assert ui.backend.calls == [] and list((ui.manager.root / "flows").iterdir()) == []
    async with served(
        tmp_path / "g", granted(settings_with()), WindowReading(0, 60, ALL_FLOWS)
    ) as ui:
        ui.backend.status = ProfileStatus(None, frozenset({"claude", "gemini"}))
        gate = (await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})).json()
        both = await ui.start(profile_id="haiku-primary-arm", confirm_token=gate["confirm_token"])
        assert (both.status_code, both.json()["error"]) == (403, "paid_surface_undeclared")
        ui.backend.status = ProfileStatus(None, frozenset({"claude"}))
        ok = await ui.start(profile_id="haiku-primary-arm", confirm_token=gate["confirm_token"])
        assert ok.status_code == 202


@pytest.mark.asyncio
async def test_an_entry_that_is_not_ready_is_listed_and_refused_with_its_reason(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        listed = (await ui.client.get("/api/profiles")).json()["profiles"]
        assert all(item["ready"] is True and item["unready_reason"] is None for item in listed)
        ui.backend.status = ProfileStatus("local_profile_missing", frozenset())
        listed = (await ui.client.get("/api/profiles")).json()["profiles"]
        assert all(item["ready"] is False for item in listed)
        assert {item["unready_reason"] for item in listed} == {"local_profile_missing"}
        refused = await ui.start()
        assert (refused.status_code, refused.json()["error"]) == (409, "local_profile_missing")
        assert ui.backend.calls == []


@pytest.mark.asyncio
async def test_a_backend_that_cannot_report_readiness_makes_the_entry_unready(
    tmp_path: Path,
) -> None:
    class Opaque(FakeBackend):
        def profile_status(self, profile: ProfileSettings) -> ProfileStatus:
            raise RuntimeError("/home/secret/path")

    async with served(tmp_path) as ui:
        ui.manager._backend = Opaque(tmp_path, ui.manager.runs_dir)
        listed = (await ui.client.get("/api/profiles")).json()
        assert "secret" not in json.dumps(listed)
        assert {item["unready_reason"] for item in listed["profiles"]} == {"profile_unreadable"}
        assert (await ui.start()).json()["error"] == "profile_unreadable"
        ui.manager._backend = ui.backend


@pytest.mark.asyncio
async def test_a_run_left_running_by_a_crashed_page_is_marked_interrupted_on_restart(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as first:
        flows = first.manager.root / "flows"
        stale = {
            "schema": "r3-test-ui-flow/1",
            "run_id": "ui-20260101t000000-aaaaaa",
            "flow": "generation",
            "profile_id": "local-8gb",
            "state": "running",
            "error_code": None,
            "stages": [{"kind": "generation", "state": "running"}],
        }
        (flows / f"{stale['run_id']}.json").write_text(json.dumps(stale), encoding="utf-8")
        done = dict(stale, run_id="ui-20260101t000000-bbbbbb", state="completed")
        (flows / f"{done['run_id']}.json").write_text(json.dumps(done), encoding="utf-8")
        root = first.manager.root
    ui_settings = settings_with()
    backend = FakeBackend(tmp_path, root / "runs")
    gate = PaidGate(lambda _paid: None, lifetime_seconds=ui_settings.confirm_token_lifetime_seconds)
    manager = RunManager(ui_settings, backend, gate, project_root=tmp_path, root=root)
    # T-INTEG-1106 (test-ui D3): construction recovers nothing, so a second ``serve`` that then
    # fails to bind leaves the live process's running records alone.
    assert manager.view("ui-20260101t000000-aaaaaa")["state"] == "running"
    manager.recover_interrupted_runs()
    view = manager.view("ui-20260101t000000-aaaaaa")
    assert (view["state"], view["error_code"]) == ("interrupted", "ui_interrupted")
    assert view["stages"] == [
        {"kind": "generation", "state": "interrupted", "outcome": "interrupted"}
    ]
    assert view["outcome"] == "interrupted"
    assert manager.view("ui-20260101t000000-bbbbbb")["state"] == "completed"
    assert manager.active == 0


@pytest.mark.asyncio
async def test_recovery_skips_its_own_runs_and_tolerates_a_record_without_a_stage_list(
    tmp_path: Path,
) -> None:
    # T-INTEG-1106 (test-ui D3): a hand-edited record with ``"stages": null`` must not crash the
    # recovery, and a run this manager started itself is never marked interrupted.
    async with served(tmp_path) as first:
        flows = first.manager.root / "flows"
        base = {
            "schema": "r3-test-ui-flow/1",
            "flow": "generation",
            "profile_id": "local-8gb",
            "state": "running",
            "error_code": None,
        }
        null_stages = dict(base, run_id="ui-20260101t000000-dddddd", stages=None)
        own: dict[str, Any] = dict(base, run_id="ui-20260101t000000-eeeeee", stages=[])
        for document in (null_stages, own):
            (flows / f"{document['run_id']}.json").write_text(json.dumps(document), "utf-8")
        first.manager._records[str(own["run_id"])] = object()  # type: ignore[assignment]
        first.manager.recover_interrupted_runs()
        stored = {
            name: json.loads((flows / f"{document['run_id']}.json").read_text("utf-8"))
            for name, document in (("null", null_stages), ("own", own))
        }
        assert (stored["null"]["state"], stored["null"]["error_code"]) == (
            "interrupted",
            "ui_interrupted",
        )
        assert stored["null"]["stages"] is None
        assert stored["own"]["state"] == "running"
        first.manager._records.pop(str(own["run_id"]))


# --- fix round 1: ids the platform reserves (C4) -----------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "token", ["nul", "con", "aux", "prn", "com1", "lpt9", "nul.txt", "ui-x.", "ui-x%20", "a" * 300]
)
async def test_a_reserved_or_oversized_id_is_a_client_error_never_a_500(
    tmp_path: Path, token: str
) -> None:
    async with served(tmp_path) as ui:
        paths = [
            f"/api/runs/{token}",
            f"/api/stages/{token}/images/0",
            f"/api/labels/{token}/case-1",
            f"/api/labels/ui-x/{token}",
        ]
        for path in paths:
            response = await ui.client.get(path)
            assert 400 <= response.status_code < 500, (path, response.status_code)
        for run in (token, "ui-x"):
            body = {"run_id": run, "case_id": token if run == "ui-x" else "case-1"}
            refused = await ui.post(
                "/api/labels", body | {"verdict": "pass", "criteria": {}, "note": ""}
            )
            assert 400 <= refused.status_code < 500
        cancel = await ui.post(f"/api/runs/{token}/cancel", {})
        assert 400 <= cancel.status_code < 500


@pytest.mark.asyncio
async def test_images_are_served_by_index_with_no_sniffing_and_unknown_indexes_are_404(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start()).json()["run_id"]
        await ui.finish(run_id)
        image = await ui.client.get(f"/api/stages/{run_id}/images/0")
        assert image.status_code == 200 and image.content == ui.backend.image
        assert image.headers["content-type"] == "image/png"
        assert image.headers["x-content-type-options"] == "nosniff"
        for index in ("1", "99", "-1", "x", "0x1", "00000"):
            assert (await ui.client.get(f"/api/stages/{run_id}/images/{index}")).status_code in {
                404,
                200,
            }
        assert (await ui.client.get(f"/api/stages/{run_id}/images/5")).status_code == 404


@pytest.mark.asyncio
async def test_a_linked_image_is_never_listed(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start()).json()["run_id"]
        await ui.finish(run_id)
        case = ui.manager.runs_dir / run_id / CASE_ID
        outside = tmp_path / "secret.png"
        outside.write_bytes(png())
        try:
            (case / "link.png").symlink_to(outside)
        except OSError:
            pytest.skip("symlinks are not available here")
        names = [path.name for path in ui.manager.images(run_id)]
        assert "link.png" not in names


def test_the_manager_refuses_a_root_outside_the_project(tmp_path: Path) -> None:
    project, outside = tmp_path / "project", tmp_path / "outside"
    project.mkdir()
    outside.mkdir()
    backend = FakeBackend(project, outside)
    gate = PaidGate(lambda _p: None, lifetime_seconds=5.0)
    with pytest.raises(ValueError):
        RunManager(settings_with(), backend, gate, project_root=project, root=outside)


def test_the_fake_backend_matches_the_protocol() -> None:
    backend: FlowBackend = FakeBackend(Path("."), Path("."))
    assert callable(backend.generate) and callable(backend.edit)


# --- WEBUI1: reference pictures (decision 1087, R-267) -----------------------------------

_FIXED_RUN = "ui-20260101t000000-aaaaaa"


def referencing(count: int = 2, **updates: Any) -> UiSettings:
    """The example catalog with references switched on for the free ``local-8gb`` entry."""

    settings = settings_with(**updates)
    profiles = [item.model_dump() for item in settings.profiles]
    profiles[0]["max_reference_images"] = count
    return UiSettings.model_validate(settings.model_dump() | {"profiles": profiles})


def picture(image_format: str = "PNG", shade: int = 90, size: int = 5) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (size, size), (shade, 40, 40)).save(buffer, format=image_format)
    return buffer.getvalue()


def animated_png() -> bytes:
    buffer = io.BytesIO()
    frames = [Image.new("RGB", (5, 5), (shade, 0, 0)) for shade in (1, 200)]
    frames[0].save(buffer, format="PNG", save_all=True, append_images=frames[1:])
    return buffer.getvalue()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def reference(data: bytes, label: object = None) -> dict[str, Any]:
    item: dict[str, Any] = {"image_base64": b64(data)}
    if label is not None:
        item["label"] = label
    return item


async def start_edit(ui: Served, *references: dict[str, Any], **body: Any) -> httpx.Response:
    payload = {"flow": "edit", "image_base64": b64(png()), "references": list(references)}
    return await ui.start(**(payload | body))


def nothing_started(ui: Served) -> bool:
    return (
        ui.backend.calls == []
        and ui.manager.active == 0
        and list((ui.manager.root / "flows").iterdir()) == []
        and list((ui.manager.root / "uploads").iterdir()) == []
    )


@pytest.mark.asyncio
async def test_references_are_stored_recorded_and_passed_to_the_edit(tmp_path: Path) -> None:
    first, second = picture("PNG", 90), picture("JPEG", 160, 6)
    async with served(tmp_path, referencing()) as ui:
        response = await start_edit(
            ui, reference(first, "red hat"), reference(second), prompt="private words"
        )
        assert response.status_code == 202, response.text
        run_id = response.json()["run_id"]
        view = await ui.finish(run_id)
        assert view["state"] == "completed"
        uploads = ui.manager.root / "uploads" / run_id
        assert sorted(item.name for item in uploads.iterdir()) == [
            "reference-1.png",
            "reference-2.jpg",
            "source.png",
        ]
        assert view["inputs"] == [
            {
                "role": role,
                "sha256": hashlib.sha256(data).hexdigest(),
                "media_type": media,
                "bytes": len(data),
                "width": width,
                "height": height,
                "label": label,
            }
            for role, data, media, width, height, label in (
                ("source", png(), "image/png", 4, 3, None),
                ("reference", first, "image/png", 5, 5, "red hat"),
                ("reference", second, "image/jpeg", 6, 6, None),
            )
        ]
        (sent,) = ui.backend.references
        assert [(item.sha256, item.media_type, item.label) for item in sent] == [
            (hashlib.sha256(first).hexdigest(), "image/png", "red hat"),
            (hashlib.sha256(second).hexdigest(), "image/jpeg", None),
        ]
        assert [(tmp_path / item.path).read_bytes() for item in sent] == [first, second]
        stored = (ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8")
        assert "private words" not in stored and "uploads" not in stored


@pytest.mark.asyncio
async def test_generate_then_edit_sends_the_references_to_the_edit_only(tmp_path: Path) -> None:
    extra = picture()
    async with served(tmp_path, referencing()) as ui:
        response = await ui.generate_edit(references=[reference(extra, "hat")])
        run_id = response.json()["run_id"]
        view = await ui.finish(run_id)
        assert view["state"] == "completed"
        assert [call[0] for call in ui.backend.calls] == ["generate", "edit"]
        (sent,) = ui.backend.references
        assert [(item.sha256, item.label) for item in sent] == [
            (hashlib.sha256(extra).hexdigest(), "hat")
        ]
        # The adopted generated picture joins the record as the edit's source.
        assert [(item["role"], item["sha256"]) for item in view["inputs"]] == [
            ("source", hashlib.sha256(ui.backend.image).hexdigest()),
            ("reference", hashlib.sha256(extra).hexdigest()),
        ]
        served_source = await ui.client.get(f"/api/runs/{run_id}/inputs/source/0")
        assert served_source.content == ui.backend.image


class _SourceOnlyBackend(FakeBackend):
    """A backend that sends no references: ``edit`` takes no ``references`` argument."""

    def accepts_references(self, _profile: ProfileSettings) -> bool:
        return False

    async def edit(  # type: ignore[override]
        self,
        profile: ProfileSettings,
        *,
        run_id: str,
        case_id: str,
        prompt: str,
        source: SourceRef,
    ) -> StageOutcome:
        return await super().edit(
            profile, run_id=run_id, case_id=case_id, prompt=prompt, source=source
        )


@pytest.mark.asyncio
async def test_a_backend_without_reference_support_keeps_edits_and_refuses_references(
    tmp_path: Path,
) -> None:
    async with served(tmp_path, referencing()) as ui:
        backend = _SourceOnlyBackend(tmp_path, ui.manager.runs_dir)
        ui.manager._backend = backend
        refused = await start_edit(ui, reference(picture()))
        assert (refused.status_code, refused.json()["error"]) == (409, "references_not_supported")
        refused = await ui.generate_edit(references=[reference(picture())])
        assert refused.json()["error"] == "references_not_supported"
        assert backend.calls == [] and list((ui.manager.root / "uploads").iterdir()) == []
        plain = await start_edit(ui)
        assert plain.status_code == 202
        assert (await ui.finish(plain.json()["run_id"]))["state"] == "completed"


@pytest.mark.asyncio
async def test_the_real_server_backend_refuses_references_on_the_correction_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The correction service's edit takes a source only, so nothing is stored or started."""

    from scripts.r3_e2e import test_ui_serve as module

    async with served(tmp_path, referencing()) as ui:
        backend = module.DriverBackend(
            SimpleNamespace(), ProjectPaths(tmp_path), module.load_driver(), root=ui.manager.root
        )
        monkeypatch.setattr(
            backend, "profile_status", lambda _profile: ProfileStatus(None, frozenset())
        )
        ui.manager._backend = backend
        refused = await start_edit(ui, reference(picture()))
        assert (refused.status_code, refused.json()["error"]) == (409, "references_not_supported")
        assert list((ui.manager.root / "uploads").iterdir()) == []
        ui.manager._backend = ui.backend


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"references": {}}, 400, "request_invalid"),
        ({"references": "x"}, 400, "request_invalid"),
        ({"references": [5]}, 400, "request_invalid"),
        ({"references": [{}]}, 400, "request_invalid"),
        ({"references": [{"label": "a"}]}, 400, "request_invalid"),
        ({"references": [{"image_base64": "AAAA", "path": "x"}]}, 400, "request_invalid"),
        ({"references": [{"image_base64": 5}]}, 400, "request_invalid"),
        ({"references": [{"image_base64": "!!!"}]}, 422, "reference_invalid"),
        ({"references": [{"image_base64": ""}]}, 422, "reference_invalid"),
        ({"references": [reference(b"not a picture")]}, 422, "reference_invalid"),
        ({"references": [reference(animated_png())]}, 422, "reference_invalid"),
        ({"references": [reference(picture("GIF"))]}, 422, "reference_invalid"),
        ({"references": [reference(picture(), 5)]}, 422, "reference_label_invalid"),
        ({"references": [reference(picture(), "")]}, 422, "reference_label_invalid"),
        ({"references": [reference(picture(), "   ")]}, 422, "reference_label_invalid"),
        ({"references": [reference(picture(), "a\x00b")]}, 422, "reference_label_invalid"),
        ({"references": [reference(picture(), "\ud800")]}, 422, "reference_label_invalid"),
        ({"references": [reference(picture(), "x" * 257)]}, 422, "reference_label_invalid"),
        ({"references": [reference(png())]}, 422, "reference_duplicate"),
        (
            {"references": [reference(picture(), "a"), reference(picture(), "b")]},
            422,
            "reference_duplicate",
        ),
        (
            {"references": [reference(picture(shade=shade)) for shade in (1, 2, 3)]},
            422,
            "too_many_references",
        ),
        (
            {"flow": "generation", "image_base64": None, "references": [reference(picture())]},
            422,
            "reference_not_accepted",
        ),
        ({"profile_id": "local-8gb-edit", "references": [reference(picture())]}, 422,
         "reference_not_accepted"),
    ],
)  # fmt: skip
async def test_a_bad_reference_is_refused_before_anything_is_stored_or_spent(
    tmp_path: Path, body: dict[str, Any], status: int, code: str
) -> None:
    async with served(tmp_path, referencing()) as ui:
        response = await start_edit(ui, **body)
        assert (response.status_code, response.json()["error"]) == (status, code)
        assert nothing_started(ui)


@pytest.mark.asyncio
async def test_an_empty_reference_list_is_a_plain_edit(tmp_path: Path) -> None:
    async with served(tmp_path) as ui:
        response = await start_edit(ui)
        assert response.status_code == 202
        await ui.finish(response.json()["run_id"])
        assert ui.backend.references == [()]


@pytest.mark.asyncio
async def test_the_reference_limits_are_the_catalog_values(tmp_path: Path) -> None:
    small, large = picture(size=4), picture(size=8)
    cases: list[tuple[UiSettings, list[dict[str, Any]], str | None]] = [
        (referencing(1), [reference(small), reference(large)], "too_many_references"),
        (referencing(3), [reference(picture(shade=n)) for n in (1, 2, 3)], None),
        (referencing(max_reference_bytes=len(large)), [reference(large)], None),
        (referencing(max_reference_bytes=len(large) - 1), [reference(large)],
         "reference_too_large"),
        (referencing(max_reference_pixels=64), [reference(large)], None),
        (referencing(max_reference_pixels=63), [reference(large)], "reference_invalid"),
        (referencing(max_reference_label_characters=5), [reference(small, "abcde")], None),
        (referencing(max_reference_label_characters=5), [reference(small, "abcdef")],
         "reference_label_invalid"),
        (referencing(accepted_image_media_types=["image/png", "image/webp"]),
         [reference(picture("WEBP"))], None),
        (referencing(accepted_image_media_types=["image/png"]),
         [reference(picture("JPEG"))], "reference_media_type_refused"),
    ]  # fmt: skip
    for number, (settings, references, code) in enumerate(cases):
        async with served(tmp_path / str(number), settings) as ui:
            response = await start_edit(ui, *references)
            if code is None:
                assert response.status_code == 202, (number, response.text)
                await ui.finish(response.json()["run_id"])
            else:
                assert response.json()["error"] == code, number
                assert nothing_started(ui)


@pytest.mark.asyncio
async def test_the_accepted_types_also_bound_the_uploaded_source_not_the_generated_one(
    tmp_path: Path,
) -> None:
    async with served(tmp_path, referencing(accepted_image_media_types=["image/jpeg"])) as ui:
        refused = await start_edit(ui)
        assert (refused.status_code, refused.json()["error"]) == (422, "upload_media_type_refused")
        assert nothing_started(ui)
        # The generated picture is the service's own output, not an upload.
        view = await ui.finish((await ui.generate_edit()).json()["run_id"])
        assert view["state"] == "completed" and len(view["stages"]) == 2


@pytest.mark.asyncio
async def test_the_page_is_told_the_reference_limits_and_the_cloud_permission(
    tmp_path: Path,
) -> None:
    settings = referencing(3, max_reference_label_characters=12)
    profiles = [item.model_dump() for item in settings.profiles]
    profiles[1].update(flows=["edit"], max_reference_images=1, reference_cloud_comparison=True)
    profiles[1]["paid"]["calls_per_run"] = {"edit": 60}
    settings = UiSettings.model_validate(settings.model_dump() | {"profiles": profiles})
    async with served(tmp_path, settings) as ui:
        listed = (await ui.client.get("/api/profiles")).json()
        assert [
            (item["max_reference_images"], item["reference_cloud_comparison"])
            for item in listed["profiles"]
        ] == [(3, False), (1, True), (0, False)]
        limits = listed["limits"]
        assert (limits["max_reference_bytes"], limits["max_reference_label_characters"]) == (
            16_777_216,
            12,
        )
        assert limits["accepted_image_media_types"] == ["image/png", "image/jpeg", "image/webp"]


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", ["reference_write", "record_save", "run_start"])
async def test_a_failed_start_leaves_no_stored_upload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: str
) -> None:
    async with served(tmp_path, referencing()) as ui:

        def refuse(*_args: Any, **_kwargs: Any) -> Any:
            raise OSError("disk full")

        if fails == "reference_write":
            real_open = Path.open

            def flaky(self: Path, *args: Any, **kwargs: Any) -> Any:
                if self.name == "reference-1.png":
                    refuse()
                return real_open(self, *args, **kwargs)

            monkeypatch.setattr(Path, "open", flaky)
        elif fails == "record_save":
            monkeypatch.setattr(ui.manager, "_save", refuse)
        else:
            monkeypatch.setattr(ui.manager, "_run", refuse)
        response = await start_edit(ui, reference(picture()))
        monkeypatch.undo()
        assert (response.status_code, response.json()["error"]) == (500, "internal_error")
        assert nothing_started(ui)


def test_storing_never_removes_a_file_it_did_not_write(tmp_path: Path) -> None:
    root = tmp_path / "ui"
    root.mkdir()
    gate = PaidGate(lambda _paid: None, lifetime_seconds=5.0)
    manager = RunManager(
        referencing(),
        FakeBackend(tmp_path, root / "runs"),
        gate,
        project_root=tmp_path,
        root=root,
    )
    images = [manager._check_reference(0, ReferenceUpload(picture(), None))]
    images.append(manager._check_reference(1, ReferenceUpload(picture(shade=1), None)))
    directory = root / "uploads" / _FIXED_RUN
    directory.mkdir()
    (directory / "reference-2.png").write_bytes(b"older")
    with pytest.raises(FileExistsError):
        manager._store_inputs(_FIXED_RUN, images, new_directory=True)
    with pytest.raises(FileExistsError):
        manager._store_inputs(_FIXED_RUN, images, new_directory=False)
    assert [item.name for item in directory.iterdir()] == ["reference-2.png"]
    assert (directory / "reference-2.png").read_bytes() == b"older"


@pytest.mark.asyncio
async def test_the_input_route_serves_only_recorded_bytes(tmp_path: Path) -> None:
    extra = picture("JPEG")
    async with served(tmp_path, referencing()) as ui:
        run_id = (await start_edit(ui, reference(extra))).json()["run_id"]
        await ui.finish(run_id)
        base = f"/api/runs/{run_id}/inputs"
        source = await ui.client.get(f"{base}/source/0")
        assert (source.status_code, source.content) == (200, png())
        assert source.headers["content-type"] == "image/png"
        assert source.headers["x-content-type-options"] == "nosniff"
        assert source.headers["cache-control"] == "no-store"
        served_reference = await ui.client.get(f"{base}/reference/0")
        assert served_reference.content == extra
        assert served_reference.headers["content-type"] == "image/jpeg"
        uploads = ui.manager.root / "uploads" / run_id
        # A file in the run's folder that the record does not name is not served.
        (uploads / "reference-2.png").write_bytes(picture(shade=3))
        for path in (
            f"{base}/reference/1",
            f"{base}/source/1",
            f"{base}/reference/-1",
            f"{base}/reference/x",
            f"{base}/reference/00000",
            f"{base}/other/0",
            f"{base}/source.png/0",
            f"{base}/%2e%2e/0",
            f"{base}/..%2f..%2fflows/0",
            "/api/runs/%2e%2e/inputs/source/0",
            "/api/runs/ui-20260101t000000-ffffff/inputs/source/0",
        ):
            refused = await ui.client.get(path)
            assert refused.status_code == 404, path
        foreign = await ui.client.get(f"{base}/source/0", headers={"host": "evil.example.test"})
        assert foreign.status_code == 421
        (uploads / "source.png").write_bytes(png(shade=200))
        changed = await ui.client.get(f"{base}/source/0")
        assert (changed.status_code, changed.json()) == (409, {"error": "input_changed"})
        (uploads / "source.png").write_bytes(png() + b"tail")
        assert (await ui.client.get(f"{base}/source/0")).json() == {"error": "input_changed"}
        (uploads / "source.png").unlink()
        gone = await ui.client.get(f"{base}/source/0")
        assert (gone.status_code, gone.json()) == (404, {"error": "input_unreadable"})


def _hand_made(tmp_path: Path, inputs: object) -> RunManager:
    """A manager over a hand-written record and its upload folder (no run is started)."""

    root = tmp_path / "ui"
    root.mkdir()
    gate = PaidGate(lambda _paid: None, lifetime_seconds=5.0)
    manager = RunManager(
        referencing(), FakeBackend(tmp_path, root / "runs"), gate, project_root=tmp_path, root=root
    )
    uploads = root / "uploads" / _FIXED_RUN
    uploads.mkdir()
    (uploads / "source.png").write_bytes(png())
    (uploads / "reference-1.png").write_bytes(picture())
    document = {"schema": "r3-test-ui-flow/1", "run_id": _FIXED_RUN, "inputs": inputs}
    (root / "flows" / f"{_FIXED_RUN}.json").write_text(json.dumps(document), encoding="utf-8")
    return manager


def _row(role: str, data: bytes, **changes: Any) -> dict[str, Any]:
    row = {
        "role": role,
        "sha256": hashlib.sha256(data).hexdigest(),
        "media_type": "image/png",
        "bytes": len(data),
    }
    return row | changes


@pytest.mark.parametrize(
    "inputs",
    [
        None,
        "x",
        [5],
        [_row("source", png(), media_type="text/html")],
        [_row("source", png(), media_type=["image/png"])],
        [_row("source", png(), bytes="80")],
        [_row("source", png(), bytes=0)],
        [_row("source", png(), bytes=True)],
        [_row("source", png(), bytes=-1)],
        [_row("other", png())],
    ],
)
def test_a_record_with_an_unusable_input_row_serves_nothing(tmp_path: Path, inputs: object) -> None:
    manager = _hand_made(tmp_path, inputs)
    with pytest.raises(RunRefusedError) as refused:
        manager.input_image(_FIXED_RUN, "source", 0)
    assert refused.value.code == "input_unknown"


def test_a_linked_upload_is_never_served(tmp_path: Path) -> None:
    manager = _hand_made(tmp_path, [_row("source", png())])
    target = manager.root / "uploads" / _FIXED_RUN / "source.png"
    outside = tmp_path / "outside.png"
    outside.write_bytes(png())
    target.unlink()
    try:
        target.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks are not available here")
    with pytest.raises(RunRefusedError) as refused:
        manager.input_image(_FIXED_RUN, "source", 0)
    assert refused.value.code == "input_unreadable"


def test_a_linked_upload_folder_is_never_served(tmp_path: Path) -> None:
    """A junction needs no privilege on Windows, so the link refusal is never skipped there."""

    manager = _hand_made(tmp_path, [_row("source", png())])
    folder = manager.root / "uploads" / _FIXED_RUN
    outside = tmp_path / "outside"
    folder.rename(outside)
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(outside), str(folder))
    else:
        folder.symlink_to(outside, target_is_directory=True)
    # The bytes behind the link match the record, so only the containment check can refuse them.
    assert (folder / "source.png").read_bytes() == png()
    with pytest.raises(RunRefusedError) as refused:
        manager.input_image(_FIXED_RUN, "source", 0)
    assert refused.value.code == "input_unreadable"


@pytest.fixture(scope="module")
def _recorded(tmp_path_factory: pytest.TempPathFactory) -> RunManager:
    inputs = [_row("source", png()), _row("reference", picture())]
    return _hand_made(tmp_path_factory.mktemp("in"), inputs)


@hypothesis_settings(deadline=None)
@given(
    run_id=st.one_of(st.just(_FIXED_RUN), st.text(max_size=30), st.none(), st.integers()),
    role=st.one_of(st.sampled_from(["source", "reference"]), st.text(max_size=20), st.none()),
    index=st.one_of(st.integers(-3, 4), st.text(max_size=3), st.booleans()),
)
def test_the_input_lookup_returns_only_the_recorded_row(
    _recorded: RunManager, run_id: object, role: object, index: object
) -> None:
    """Invariant: bytes come back only for a recorded (run, role, index), else a refusal."""

    known = {("source", 0): png(), ("reference", 0): picture()}
    try:
        data, media_type = _recorded.input_image(run_id, role, index)
    except RunRefusedError as refused:
        assert refused.status == 404
        assert not (run_id == _FIXED_RUN and type(index) is int and (role, index) in known)
        return
    assert run_id == _FIXED_RUN and type(index) is int
    assert data == known[(str(role), index)] and media_type == "image/png"


@hypothesis_settings(deadline=None)
@given(label=st.one_of(st.text(max_size=12), st.just("\ud800"), st.just("a\x00"), st.none()))
def test_a_label_is_accepted_only_as_short_plain_text(
    _recorded: RunManager, label: str | None
) -> None:
    limit = 8
    manager = _recorded
    previous = manager._settings
    manager._settings = previous.model_copy(update={"max_reference_label_characters": limit})
    usable = label is None or (
        bool(label.strip())
        and len(label) <= limit
        and "\x00" not in label
        and not any("\ud800" <= char <= "\udfff" for char in label)
    )
    try:
        image = manager._check_reference(0, ReferenceUpload(picture(), label))
    except RunRefusedError as refused:
        assert refused.code == "reference_label_invalid" and not usable
    else:
        assert usable and image.label == label
    finally:
        manager._settings = previous


def test_the_page_offers_references_with_thumbnails_and_the_cloud_note() -> None:
    page = (ROOT / "src/image_correction/test_ui/page.html").read_text(encoding="utf-8")
    assert 'id="referenceRow" hidden' in page and "body.references" in page
    assert "also sent to the cloud judge" in page
    assert "profile.reference_cloud_comparison" in page
    # Thumbnails are drawn on a canvas, so the policy needs no blob: or data: images.
    assert "createImageBitmap" in page and "createObjectURL" not in page
    assert "/inputs/" in page


# --- the restore control (decisions 1211 and 1212) -----------------------------------------


def _edit_body(flow: str) -> dict[str, Any]:
    own = {"image_base64": b64(png())} if flow == "edit" else {"edit_prompt": "more"}
    return {"flow": flow, **own}


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["edit", "generate_edit"])
@pytest.mark.parametrize("choice", [None, True, False])
async def test_the_restore_choice_reaches_the_edit_stage_and_is_recorded(
    tmp_path: Path, flow: str, choice: bool | None
) -> None:
    stated = {} if choice is None else {"keep_unchanged": choice}
    async with served(tmp_path) as ui:
        response = await ui.start(**_edit_body(flow), **stated)
        assert response.status_code == 202, response.text
        view = await ui.finish(response.json()["run_id"])
        assert ui.backend.restore_choices == [choice]
        assert ("keep_unchanged" in view) is (choice is not None)
        assert view.get("keep_unchanged") is choice


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("flow", "value", "code"),
    [
        ("edit", "on", "keep_unchanged_invalid"),
        ("generate_edit", 1, "keep_unchanged_invalid"),
        ("generation", True, "keep_unchanged_not_accepted"),
    ],
)
async def test_a_restore_choice_that_cannot_apply_starts_nothing(
    tmp_path: Path, flow: str, value: object, code: str
) -> None:
    body = {"flow": flow} if flow == "generation" else _edit_body(flow)
    async with served(tmp_path) as ui:
        response = await ui.start(**body, keep_unchanged=value)
        assert (response.status_code, response.json()["error"]) == (422, code)
        assert nothing_started(ui)


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["edit", "generate_edit"])
async def test_a_profile_that_refuses_the_choice_is_named_before_anything_runs(
    tmp_path: Path, flow: str
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.status = ProfileStatus(None, frozenset(), restore_choice_refused=True)
        listed = (await ui.client.get("/api/profiles")).json()["profiles"]
        assert all(item["restore_choice_refused"] is True for item in listed)
        for choice in (True, False):
            response = await ui.start(**_edit_body(flow), keep_unchanged=choice)
            assert response.status_code == 422
            assert response.json()["error"] == "keep_unchanged_override_refused"
            assert nothing_started(ui)
        # Without a choice the profile's own setting applies and the run starts.
        assert (await ui.start(**_edit_body(flow))).status_code == 202


RESTORED = {
    "requested": True,
    "effective": True,
    "restored_fraction": 0.4321,
    "skip_reason": None,
}


class _RestoredEdit(FakeBackend):
    """Leaves the details document (correction route) or job record (pipeline route) of an edit."""

    pipeline = False

    async def _write(self, run_id: str, case_id: str, kind: str = "generate") -> StageOutcome:
        outcome = await super()._write(run_id, case_id, kind)
        case = self.runs_dir / run_id / case_id
        if self.pipeline:
            (case / "details.json").unlink()
            record = {"correction": {"status": "corrected", "keep_unchanged": RESTORED}}
            document = {"state": "completed", "reason_code": None, "record": record}
            (case / "job.json").write_text(json.dumps(document), encoding="utf-8")
        else:
            details = {"verdict": None, "keep_unchanged": RESTORED}
            (case / "details.json").write_text(json.dumps(details), encoding="utf-8")
        return outcome


@pytest.mark.asyncio
@pytest.mark.parametrize("pipeline", [False, True])
async def test_the_edit_stage_shows_what_the_restore_step_did(
    tmp_path: Path, pipeline: bool
) -> None:
    profiles = [item.model_dump() for item in settings_with().profiles]
    if pipeline:
        first = profiles[0]
        first |= {
            "edit_route": "pipeline",
            "edit_provider_profile_id": None,
            "edit_policy": None,
            "edit_runtime_profile": first["generation_runtime_profile"],
            "edit_client_config": first["generation_client_config"],
        }
    async with served(tmp_path, settings_with(profiles=profiles)) as ui:
        backend = _RestoredEdit(tmp_path, ui.manager.runs_dir)
        backend.pipeline = pipeline
        ui.manager._backend = backend
        response = await ui.start(**_edit_body("edit"), keep_unchanged=True)
        (stage,) = (await ui.finish(response.json()["run_id"]))["stages"]
        assert stage["details"]["keep_unchanged"] == RESTORED


def test_the_page_script_sends_the_restore_choice_and_explains_the_result() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is required for the offline page script test")
    result = subprocess.run(
        [
            node,
            str(Path(__file__).with_name("keepui_test_ui_restore.cjs")),
            str(ROOT / "src/image_correction/test_ui/page.html"),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        # Bound a hung Node process without timing cold startup on shared CI runners.
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
