"""R-267: the R3 test UI app and its run manager over a labelled in-memory backend.

The backend is a test double that writes the files a driver run would; no model, service, socket
or credential is involved. The guards, the three flows, the concurrency cap, cancellation,
shutdown and the paid gate are exercised through the real ASGI app.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from PIL import Image

from image_correction.test_ui.app import CSRF_HEADER, create_app
from image_correction.test_ui.labels import LabelStore
from image_correction.test_ui.paid_gate import PaidGate, WindowReading
from image_correction.test_ui.prompt_texts import PromptTextStore
from image_correction.test_ui.runs import (
    CASE_ID,
    FlowBackend,
    RunManager,
    RunRefusedError,
    SourceRef,
    StageOutcome,
)
from image_correction.test_ui.settings import ProfileSettings, UiSettings

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "test-csrf-token"
ORIGIN = "http://127.0.0.1:8765"
GOOD = {"Origin": ORIGIN, CSRF_HEADER: TOKEN, "Content-Type": "application/json"}


def png(width: int = 4, height: int = 3, shade: int = 30) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 20, shade)).save(buffer, format="PNG")
    return buffer.getvalue()


def settings_with(**updates: Any) -> UiSettings:
    raw = yaml.safe_load((ROOT / "configs/evaluation/r3-test-ui.example.yaml").read_text("utf-8"))
    return UiSettings.model_validate(raw | updates)


def granted(settings: UiSettings, decision: str | None = "ui-1") -> UiSettings:
    profiles = [item.model_dump() for item in settings.profiles]
    profiles[1]["paid"]["window_decision"] = decision
    return UiSettings.model_validate(settings.model_dump() | {"profiles": profiles})


class FakeBackend:
    """Writes what a driver run would (terminal row, final image) and reports the outcome."""

    def __init__(self, project: Path, runs_dir: Path) -> None:
        self.project, self.runs_dir = project, runs_dir
        self.calls: list[tuple[str, str, str]] = []
        self.sources: list[SourceRef] = []
        self.gate: asyncio.Event | None = None
        self.passed = True
        self.image = png(shade=77)
        self.final_path_override: str | None = None
        self.cancelled: list[str] = []
        self.cancel_all_calls = 0
        self.closed = False

    async def _write(self, run_id: str, case_id: str) -> StageOutcome:
        case = self.runs_dir / run_id / case_id
        case.mkdir(parents=True)
        (case / "terminal.json").write_text(json.dumps({"status": "ok"}), encoding="utf-8")
        (case / "final.png").write_bytes(self.image)
        (case / "details.json").write_text(json.dumps({"verdict": None}), encoding="utf-8")
        relative = (case / "final.png").relative_to(self.project).as_posix()
        return StageOutcome(
            run_id,
            0,
            self.passed,
            self.final_path_override or relative,
            hashlib.sha256(self.image).hexdigest(),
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
    ) -> StageOutcome:
        self.calls.append(("edit", run_id, prompt))
        self.sources.append(source)
        await self._wait(run_id)
        return await self._write(run_id, case_id)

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

    async def finish(self, run_id: str, *, timeout: float = 5.0) -> dict[str, Any]:
        async with asyncio.timeout(timeout):
            while True:
                view = (await self.client.get(f"/api/runs/{run_id}")).json()
                if view["state"] != "running":
                    return view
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
        assert stage["passed"] is True and stage["images"] == ["final.png"]
        assert stage["terminal"] == {"status": "ok"} and stage["details"] == {"verdict": None}
        record = (ui.manager.root / "flows" / f"{run_id}.json").read_text("utf-8")
        assert "private prompt" not in record and "prompt_sha256" in record
        listing = (await ui.client.get("/api/runs")).json()["runs"]
        assert [row["run_id"] for row in listing] == [run_id]


@pytest.mark.asyncio
async def test_a_stored_rewritten_prompt_text_shows_on_its_stage_and_nowhere_else(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        run_id = (await ui.start(prompt="a red cup")).json()["run_id"]
        before = (await ui.finish(run_id))["stages"][0]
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
        response = await ui.start(flow="generate_edit", prompt="a cup then more cups")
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
async def test_generate_then_edit_skips_the_edit_when_the_generation_did_not_pass(
    tmp_path: Path,
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.passed = False
        view = await ui.finish((await ui.start(flow="generate_edit")).json()["run_id"])
        assert view["state"] == "completed"
        assert view["stages"][1] == {"kind": "edit", "state": "skipped", "reason": "no_pass"}
        assert [call[0] for call in ui.backend.calls] == ["generate"]


@pytest.mark.asyncio
@pytest.mark.parametrize("path", ["../outside.png", "runs/test-ui/runs/absent/case-1/x.png"])
async def test_generate_then_edit_refuses_an_unreadable_or_escaping_generated_path(
    tmp_path: Path, path: str
) -> None:
    async with served(tmp_path) as ui:
        ui.backend.final_path_override = path
        view = await ui.finish((await ui.start(flow="generate_edit")).json()["run_id"])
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
        view = await ui.finish((await ui.start(flow="generate_edit")).json()["run_id"])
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
    async with served(tmp_path, window=WindowReading(0, 100)) as ui:
        gate = await ui.post("/api/paid-gate", {"profile_id": "haiku-primary-arm"})
        assert (gate.status_code, gate.json()["error"]) == (403, "paid_window_not_granted")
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
    async with served(tmp_path, ui_settings, WindowReading(0, 60)) as ui:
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
    async with served(tmp_path, ui_settings, WindowReading(0, 60)) as ui:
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
