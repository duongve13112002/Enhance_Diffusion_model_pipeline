"""Runs of the R3 test UI (R-267): admission, the three flows, lifecycle and read-only views.

The manager owns no model, client or driver: every stage goes through an injected
:class:`FlowBackend`. It enforces the bounds (prompt, upload, concurrent runs), the paid gate,
the layout under the UI root, and the shutdown contract (every task cancelled and awaited, then
the backend cancels its remote jobs and closes its clients).

Layout below ``root`` (the validated ``runs_subdir``): ``uploads/<run>/source.<ext>``,
``runs/<stage run>/<case>/...`` (the driver's output), ``flows/<run>.json`` (the record, with the
parent link of a generate-then-edit chain), ``labels/`` and ``exports/`` (``labels.py``).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import re
import secrets
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Protocol

from image_correction.image_headers import read_encoded_image_header
from image_correction.test_ui.documents import encode_document, has_lone_surrogate, read_document
from image_correction.test_ui.ids import (
    IdRefusedError,
    check_profile_id,
    check_run_id,
    contained_child,
)
from image_correction.test_ui.outcome import (
    clean_reason_codes,
    clean_token,
    stage_outcome,
    stored_label,
    with_outcome,
)
from image_correction.test_ui.paid_gate import PaidGate, PaidGateRefusedError
from image_correction.test_ui.prompt_texts import PromptTextStore
from image_correction.test_ui.settings import FLOWS, ProfileSettings, UiSettings
from image_correction.test_ui.views import generation_details

FLOW_SCHEMA: Final = "r3-test-ui-flow/1"
CASE_ID: Final = "case-1"
_ERROR_CODE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_EXTENSIONS: Final = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_IMAGE_SUFFIXES: Final = frozenset({".png", ".jpg", ".jpeg", ".webp"})
# Safety-bound: how many runs the page lists.
_MAX_LISTED_RUNS: Final = 50
_MAX_IMAGES_PER_RUN: Final = 64


class RunRefusedError(Exception):
    """An admission or lookup refusal: a fixed ``code`` and the HTTP status that carries it."""

    def __init__(self, code: str, status: int) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


@dataclass(frozen=True, slots=True)
class SourceRef:
    """An edit source: a project-relative path under ``uploads/`` or a delivered image."""

    path: str
    sha256: str
    media_type: str


@dataclass(frozen=True, slots=True)
class StageOutcome:
    """What one driver run reports back to the flow."""

    run_id: str
    exit_code: int
    passed: bool
    final_path: str | None
    final_sha256: str | None
    # What the service's terminal row says about the result (None when the row does not say):
    # the deliverable label, its reason codes, the job status token and the seed of the delivered
    # candidate. They reach the run record so the view never has to read a lifecycle word as a
    # result (R-267).
    label: str | None = None
    reason_codes: tuple[str, ...] = ()
    status: str | None = None
    seed: int | None = None


@dataclass(frozen=True, slots=True)
class ProfileStatus:
    """What the backend found out about one catalog entry from its runtime profiles.

    ``reason`` is None when the entry can run (every runtime profile it needs exists, loads and
    has what its flows need), else one fixed code. ``paid_providers`` are the providers the
    loaded runtime profile can spend through for this entry's plan, derived from the profile and
    never from the catalog's own ``paid`` block (R-267, S05)."""

    reason: str | None
    paid_providers: frozenset[str]


class FlowBackend(Protocol):
    """The services behind the page. It never starts a model; it drives running services."""

    def profile_status(self, profile: ProfileSettings) -> ProfileStatus: ...

    async def generate(
        self, profile: ProfileSettings, *, run_id: str, case_id: str, prompt: str
    ) -> StageOutcome: ...

    async def edit(
        self,
        profile: ProfileSettings,
        *,
        run_id: str,
        case_id: str,
        prompt: str,
        source: SourceRef,
    ) -> StageOutcome: ...

    async def cancel_all(self) -> None: ...

    async def aclose(self) -> None: ...


@dataclass(slots=True)
class RunRecord:
    run_id: str
    flow: str
    profile_id: str
    prompt_sha256: str
    prompt_characters: int
    created_at: str
    # The edit instruction of a generate-then-edit run (its own input, not the generation
    # prompt); None for the other flows, where ``prompt`` is the only instruction.
    edit_prompt_sha256: str | None = None
    edit_prompt_characters: int | None = None
    state: str = "running"
    error_code: str | None = None
    stages: list[dict[str, Any]] = field(default_factory=list)
    paid_calls_reserved: int = 0

    def document(self) -> dict[str, Any]:
        return {
            "schema": FLOW_SCHEMA,
            "run_id": self.run_id,
            "flow": self.flow,
            "profile_id": self.profile_id,
            "prompt_sha256": self.prompt_sha256,
            "prompt_characters": self.prompt_characters,
            "edit_prompt_sha256": self.edit_prompt_sha256,
            "edit_prompt_characters": self.edit_prompt_characters,
            "created_at": self.created_at,
            "state": self.state,
            "error_code": self.error_code,
            "stages": [dict(stage) for stage in self.stages],
            "paid_calls_reserved": self.paid_calls_reserved,
        }


def _write_atomic(path: Path, document: Mapping[str, Any]) -> None:
    data = encode_document(document)
    descriptor, name = tempfile.mkstemp(dir=path.parent, prefix=".flow-", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise


class RunManager:
    def __init__(
        self,
        settings: UiSettings,
        backend: FlowBackend,
        gate: PaidGate,
        *,
        project_root: Path,
        root: Path,
    ) -> None:
        self._settings = settings
        self._backend = backend
        self._gate = gate
        self._project_root = project_root.resolve(strict=True)
        self._root = root.resolve(strict=True)
        if not self._root.is_relative_to(self._project_root):
            raise ValueError("the UI root must stay inside the project")
        for name in ("uploads", "runs", "flows", "labels", "exports"):
            (self._root / name).mkdir(exist_ok=True)
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._records: dict[str, RunRecord] = {}
        self._closed = False

    def recover_interrupted_runs(self) -> None:
        """A record still ``running`` on disk belongs to a UI process that is gone (a crash or a
        kill): this manager has no task for it, so it is marked ``interrupted`` once.

        The caller invokes this only after its own server holds the port. Construction never
        recovers, so a second ``serve`` on the same root that then fails to bind leaves the live
        process's records alone. A run this manager started itself is never touched."""

        flows = self._root / "flows"
        try:
            names = [item.name for item in flows.iterdir()]
        except OSError:
            return
        for name in names:
            path = flows / name
            document = read_document(path) if name.endswith(".json") else None
            if (
                not isinstance(document, dict)
                or document.get("schema") != FLOW_SCHEMA
                or document.get("state") != "running"
                or path.stem in self._records
            ):
                continue
            document["state"] = "interrupted"
            document["error_code"] = "ui_interrupted"
            stages = document.get("stages")
            # A hand-edited record may carry no stage list (null or another type): it is kept as is.
            if isinstance(stages, list):
                document["stages"] = [
                    {**stage, "state": "interrupted"}
                    if isinstance(stage, dict) and stage.get("state") == "running"
                    else stage
                    for stage in stages
                ]
            with contextlib.suppress(OSError):
                _write_atomic(path, document)

    @property
    def root(self) -> Path:
        return self._root

    @property
    def runs_dir(self) -> Path:
        return self._root / "runs"

    @property
    def active(self) -> int:
        return sum(1 for task in self._tasks.values() if not task.done())

    # --- admission ---------------------------------------------------------------------

    def profiles(self) -> list[dict[str, Any]]:
        statuses = {item.profile_id: self._status(item) for item in self._settings.profiles}
        return [
            {
                "profile_id": item.profile_id,
                "label": item.label,
                "flows": list(item.flows),
                # Whether the runtime profiles this entry names exist and load (a fixed code if
                # not); the page shows it and ``start`` refuses the same entry with the same code.
                "ready": statuses[item.profile_id].reason is None,
                "unready_reason": statuses[item.profile_id].reason,
                "paid": None
                if item.paid is None
                else {
                    "provider": item.paid.provider,
                    "calls_per_run": item.paid.calls_per_run,
                    "window_granted": item.paid.window_decision is not None,
                },
            }
            for item in self._settings.profiles
        ]

    def profile(self, profile_id: object) -> ProfileSettings:
        try:
            checked = check_profile_id(profile_id)
        except IdRefusedError:
            raise RunRefusedError("profile_unknown", 404) from None
        profile = self._settings.profile(checked)
        if profile is None:
            raise RunRefusedError("profile_unknown", 404)
        return profile

    def _status(self, profile: ProfileSettings) -> ProfileStatus:
        try:
            return self._backend.profile_status(profile)
        except Exception as error:
            code = getattr(error, "code", None)
            valid = isinstance(code, str) and _ERROR_CODE.fullmatch(code) is not None
            return ProfileStatus(code if valid else "profile_unreadable", frozenset())

    def _check_prompt(self, value: object, code: str) -> str:
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > self._settings.max_prompt_characters
            or "\x00" in value
            # A lone surrogate cannot be stored or sent as UTF-8 text without loss.
            or has_lone_surrogate(value)
        ):
            raise RunRefusedError(code, 422)
        return value

    def _check_upload(self, data: object) -> tuple[bytes, str]:
        settings = self._settings
        if not isinstance(data, bytes) or not data:
            raise RunRefusedError("upload_missing", 422)
        if len(data) > settings.max_upload_bytes:
            raise RunRefusedError("upload_too_large", 413)
        try:
            header = read_encoded_image_header(data, max_image_pixels=settings.max_upload_pixels)
        except ValueError:
            raise RunRefusedError("upload_invalid", 422) from None
        return data, header.media_type

    async def start(
        self,
        *,
        flow: object,
        profile_id: object,
        prompt: object,
        upload: bytes | None,
        token: object,
        edit_prompt: object = None,
    ) -> dict[str, Any]:
        if self._closed:
            raise RunRefusedError("ui_shutting_down", 503)
        profile = self.profile(profile_id)
        if flow not in FLOWS or flow not in profile.flows:
            raise RunRefusedError("flow_not_offered", 422)
        prompt = self._check_prompt(prompt, "prompt_invalid")
        if flow == "generate_edit":
            # The edit stage has its own instruction; it is never the generation prompt reused.
            edit_prompt = self._check_prompt(edit_prompt, "edit_prompt_invalid")
        elif edit_prompt is not None:
            raise RunRefusedError("edit_prompt_not_accepted", 422)
        self._check_ready(profile.model_copy(update={"flows": (flow,)}))
        source: tuple[bytes, str] | None = None
        if flow == "edit":
            source = self._check_upload(upload)
        elif upload is not None:
            raise RunRefusedError("upload_not_accepted", 422)
        if self.active >= self._settings.max_concurrent_runs:
            raise RunRefusedError("too_many_runs", 429)
        run_id = f"ui-{datetime.now(UTC):%Y%m%dt%H%M%S}-{secrets.token_hex(3)}"
        record_path = self._root / "flows" / f"{run_id}.json"
        if run_id in self._records or record_path.exists():
            raise RunRefusedError("run_id_conflict", 409)
        payment = (
            contextlib.nullcontext(0)
            if profile.paid is None
            else self._gate.pending(profile, token, run_id, str(flow))
        )
        source_ref: SourceRef | None = None
        try:
            with payment as reserved:
                record = RunRecord(
                    run_id=run_id,
                    flow=str(flow),
                    profile_id=profile.profile_id,
                    prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
                    prompt_characters=len(prompt),
                    edit_prompt_sha256=None
                    if edit_prompt is None
                    else hashlib.sha256(edit_prompt.encode("utf-8")).hexdigest(),
                    edit_prompt_characters=None if edit_prompt is None else len(edit_prompt),
                    created_at=datetime.now(UTC).isoformat(),
                    paid_calls_reserved=reserved,
                )
                source_ref = self._store_upload(run_id, source) if source is not None else None
                self._records[run_id] = record
                self._save(record)
                work = self._run(record, profile, prompt, source_ref, edit_prompt)
                try:
                    task = asyncio.create_task(work, name=f"test-ui-{run_id}")
                except BaseException:
                    work.close()
                    raise
                self._tasks[run_id] = task
                task.add_done_callback(lambda done: self._finish_task(record, done))
        except PaidGateRefusedError as refusal:
            raise RunRefusedError(refusal.code, 403) from None
        except BaseException:
            self._records.pop(run_id, None)
            with contextlib.suppress(OSError):
                record_path.unlink(missing_ok=True)
            if source_ref is not None:
                with contextlib.suppress(OSError):
                    target = self._project_root / source_ref.path
                    target.unlink(missing_ok=True)
                    target.parent.rmdir()
            raise
        return with_outcome(record.document())

    def _finish_task(self, record: RunRecord, task: asyncio.Task[None]) -> None:
        self._gate.release(record.profile_id, record.run_id)
        # Cancellation before the first coroutine step never enters its cleanup block.
        if task.cancelled() and record.state == "running":
            record.state = "cancelled"
            with contextlib.suppress(OSError):
                self._save(record)

    def _check_ready(self, profile: ProfileSettings) -> None:
        """Refuse an entry whose runtime profiles do not load, and a paid surface nobody declared.

        The providers the loaded runtime profile can spend through are derived from it (not from
        the catalog's ``paid`` block); the block must name every one of them, else the run would
        spend without the paid gate having been asked (S05)."""

        status = self._status(profile)
        if status.reason is not None:
            raise RunRefusedError(status.reason, 409)
        declared = frozenset() if profile.paid is None else frozenset({profile.paid.provider})
        if status.paid_providers - declared:
            raise RunRefusedError("paid_surface_undeclared", 403)

    def _store_upload(self, run_id: str, source: tuple[bytes, str]) -> SourceRef:
        data, media_type = source
        directory = contained_child(self._root / "uploads", run_id)
        directory.mkdir()
        target = directory / f"source.{_EXTENSIONS[media_type]}"
        try:
            with target.open("xb") as handle:
                handle.write(data)
        except BaseException:
            with contextlib.suppress(OSError):
                target.unlink(missing_ok=True)
                directory.rmdir()
            raise
        return SourceRef(
            target.relative_to(self._project_root).as_posix(),
            hashlib.sha256(data).hexdigest(),
            media_type,
        )

    def _save(self, record: RunRecord) -> None:
        _write_atomic(self._root / "flows" / f"{record.run_id}.json", record.document())

    # --- the flows ---------------------------------------------------------------------

    async def _run(
        self,
        record: RunRecord,
        profile: ProfileSettings,
        prompt: str,
        source: SourceRef | None,
        edit_prompt: str | None,
    ) -> None:
        try:
            if record.flow == "generation":
                await self._stage(record, "generation", self._generate(profile, record, prompt))
            elif record.flow == "edit":
                if source is None:
                    raise RunRefusedError("upload_missing", 422)
                await self._stage(
                    record,
                    "edit",
                    self._edit(profile, record, prompt, source),
                    source_sha256=source.sha256,
                )
            else:
                if edit_prompt is None:
                    raise RunRefusedError("edit_prompt_invalid", 422)
                await self._generate_then_edit(record, profile, prompt, edit_prompt)
            if record.state == "running":
                record.state = "completed"
        except asyncio.CancelledError:
            record.state = "cancelled"
            raise
        except RunRefusedError as refusal:
            record.state, record.error_code = "failed", refusal.code
        except Exception as error:
            # The backend's error text is never shown. Only a fixed ``code`` token of the
            # driver or client errors is kept (they carry no path, prompt or provider text).
            code = getattr(error, "code", None)
            record.state = "failed"
            record.error_code = (
                code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else "run_failed"
            )
        finally:
            self._gate.release(profile.profile_id, record.run_id)
            with contextlib.suppress(OSError):
                self._save(record)

    async def _stage(self, record: RunRecord, kind: str, work: Any, **fields: Any) -> StageOutcome:
        entry: dict[str, Any] = {"kind": kind, "state": "running", **fields}
        record.stages.append(entry)
        self._save(record)
        try:
            outcome: StageOutcome = await work
        except asyncio.CancelledError:
            entry["state"] = "cancelled"
            raise
        except BaseException:
            entry["state"] = "failed"
            raise
        entry.update(
            state="finished",
            run_id=outcome.run_id,
            exit_code=outcome.exit_code,
            passed=outcome.passed,
            final_sha256=outcome.final_sha256,
            label=stored_label(outcome.label),
            reason_codes=clean_reason_codes(list(outcome.reason_codes)),
            status=clean_token(outcome.status),
            seed=outcome.seed if type(outcome.seed) is int else None,
        )
        self._save(record)
        return outcome

    def _generate(self, profile: ProfileSettings, record: RunRecord, prompt: str) -> Any:
        suffix = "-g" if record.flow == "generate_edit" else ""
        stage_id = check_run_id(f"{record.run_id}{suffix}")
        return self._backend.generate(profile, run_id=stage_id, case_id=CASE_ID, prompt=prompt)

    def _edit(
        self,
        profile: ProfileSettings,
        record: RunRecord,
        prompt: str,
        source: SourceRef,
    ) -> Any:
        suffix = "-e" if record.flow == "generate_edit" else ""
        stage_id = check_run_id(f"{record.run_id}{suffix}")
        return self._backend.edit(
            profile, run_id=stage_id, case_id=CASE_ID, prompt=prompt, source=source
        )

    async def _generate_then_edit(
        self, record: RunRecord, profile: ProfileSettings, prompt: str, edit_prompt: str
    ) -> None:
        generated = await self._stage(record, "generation", self._generate(profile, record, prompt))
        if not generated.passed or generated.final_path is None or generated.final_sha256 is None:
            # Nothing verified was generated: the edit of "the just-generated image" has no input.
            record.stages.append({"kind": "edit", "state": "skipped", "reason": "no_pass"})
            return
        source = self._adopt_generated(record.run_id, generated)
        await self._stage(
            record,
            "edit",
            self._edit(profile, record, edit_prompt, source),
            parent_run_id=generated.run_id,
            source_sha256=source.sha256,
        )

    def _adopt_generated(self, run_id: str, generated: StageOutcome) -> SourceRef:
        """Copy the delivered image into this run's uploads after re-hashing it.

        The edit stage edits exactly the bytes the generation stage reported (a changed or
        unreadable file is a refusal), never a path that may change between the two stages."""

        if generated.final_path is None or generated.final_sha256 is None:
            raise RunRefusedError("generated_image_unreadable", 500)
        path = contained_child(self._project_root, *Path(generated.final_path).parts)
        try:
            data = path.read_bytes()
        except OSError:
            raise RunRefusedError("generated_image_unreadable", 500) from None
        if hashlib.sha256(data).hexdigest() != generated.final_sha256:
            raise RunRefusedError("generated_image_changed", 500)
        data, media_type = self._check_upload(data)
        return self._store_upload(run_id, (data, media_type))

    # --- control and lifecycle --------------------------------------------------------

    async def cancel(self, run_id: object) -> dict[str, Any]:
        try:
            checked = check_run_id(run_id)
        except IdRefusedError:
            raise RunRefusedError("run_unknown", 404) from None
        task = self._tasks.get(checked)
        record = self._records.get(checked)
        if task is None or record is None:
            raise RunRefusedError("run_unknown", 404)
        if not task.done():
            task.cancel()
            await asyncio.wait({task}, timeout=self._settings.shutdown_grace_seconds)
        return with_outcome(record.document())

    async def shutdown(self) -> None:
        """Cancel and await every run, then cancel remote jobs and close the clients."""

        self._closed = True
        tasks = [task for task in self._tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=self._settings.shutdown_grace_seconds)
        try:
            await self._backend.cancel_all()
        finally:
            await self._backend.aclose()

    # --- read-only views --------------------------------------------------------------

    def list_runs(self) -> list[dict[str, Any]]:
        flows = self._root / "flows"
        try:
            names = sorted((item.name for item in flows.iterdir()), reverse=True)
        except OSError:
            return []
        rows: list[dict[str, Any]] = []
        for name in names:
            stem = name.removesuffix(".json")
            if stem == name:
                continue
            try:
                run_id = check_run_id(stem)
            except IdRefusedError:
                continue
            live = self._records.get(run_id)
            document = live.document() if live is not None else read_document(flows / name)
            if isinstance(document, dict) and document.get("schema") == FLOW_SCHEMA:
                rows.append(with_outcome(document))
            if len(rows) >= _MAX_LISTED_RUNS:
                break
        return rows

    def view(self, run_id: object) -> dict[str, Any]:
        """The record plus, for every finished stage, its case rows (terminal, details, images)."""

        try:
            checked = check_run_id(run_id)
        except IdRefusedError:
            raise RunRefusedError("run_unknown", 404) from None
        live = self._records.get(checked)
        document = (
            live.document()
            if live is not None
            else read_document(self._root / "flows" / f"{checked}.json")
        )
        if not isinstance(document, dict) or document.get("schema") != FLOW_SCHEMA:
            raise RunRefusedError("run_unknown", 404)
        stages = []
        for stage in document.get("stages", []):
            stage_view = dict(stage)
            stage_run = stage.get("run_id")
            if isinstance(stage_run, str):
                # An image counts as a pass only when the stage's own outcome is ``passed``
                # (a contradictory label and flag read ``unknown`` and flag no image).
                stage_view.update(
                    self._case_view(
                        stage_run, str(stage.get("kind")), stage_outcome(stage) == "passed"
                    )
                )
            stages.append(stage_view)
        return with_outcome({**document, "stages": stages})

    def _case_view(self, stage_run_id: str, kind: str, passed: bool) -> dict[str, Any]:
        try:
            case_dir = contained_child(self.runs_dir, check_run_id(stage_run_id), CASE_ID)
        except IdRefusedError:
            return {"terminal": None, "details": None, "prompt_text": None, "images": []}
        terminal = read_document(case_dir / "terminal.json")
        terminal = terminal if isinstance(terminal, dict) else None
        details = read_document(case_dir / "details.json")
        prompt_text = None
        if kind == "generation":
            job = read_document(case_dir / "job.json")
            job_id = job.get("job_id") if isinstance(job, dict) else None
            if isinstance(job_id, str) and (terminal is None or terminal.get("job_id") == job_id):
                prompt_text = PromptTextStore(self._root).read(
                    stage_run_id, CASE_ID, expected_job_id=job_id
                )
            details = generation_details(
                job, read_document(case_dir / "timing.json"), terminal, prompt_text
            )
        delivered = None if terminal is None else terminal.get("deliverable_file")
        images = self.images(stage_run_id)
        return {
            "terminal": terminal,
            "details": details if isinstance(details, dict) else None,
            "prompt_text": (
                None
                if prompt_text is None
                else {
                    "generator_prompt": prompt_text["generator_prompt"],
                    "enhanced_prompt": prompt_text["enhanced_prompt"],
                }
            ),
            "images": [self._image_entry(case_dir, item, delivered, passed) for item in images],
        }

    def _image_entry(
        self, case_dir: Path, image: Path, delivered: object, passed: bool
    ) -> dict[str, Any]:
        role = self._image_role(case_dir, image, delivered)
        # ``passed`` is true only for the delivered image of a stage that verified as a pass; the
        # delivered image of any other stage is what the service returned, not a pass.
        return {"name": image.name, "role": role, "passed": role == "delivered" and passed}

    @staticmethod
    def _image_role(case_dir: Path, image: Path, delivered: object) -> str:
        """``delivered`` is the one image the run reports as its result; every other stored
        image is a candidate the service made (it is not what the run delivered)."""

        relative = image.relative_to(case_dir).as_posix()
        if isinstance(delivered, str) and relative == delivered:
            return "delivered"
        return "candidate" if relative.startswith("candidates/") else "other"

    def images(self, stage_run_id: str) -> Sequence[Path]:
        """Image files of one stage's case, in a stable order (the page addresses them by index)."""

        case_dir = contained_child(self.runs_dir, check_run_id(stage_run_id), CASE_ID)
        found: list[Path] = []
        if not case_dir.is_dir():
            return found
        for base, names, files in os.walk(case_dir, followlinks=False):
            names[:] = sorted(name for name in names if not (Path(base) / name).is_symlink())
            for name in sorted(files):
                path = Path(base) / name
                if path.suffix.lower() in _IMAGE_SUFFIXES and not path.is_symlink():
                    found.append(path)
            if len(found) >= _MAX_IMAGES_PER_RUN:
                break
        return sorted(found)[:_MAX_IMAGES_PER_RUN]

    def image_path(self, stage_run_id: str, index: object) -> Path:
        files = self.images(stage_run_id)
        if type(index) is not int or not 0 <= index < len(files):
            raise RunRefusedError("image_unknown", 404)
        resolved = files[index].resolve(strict=True)
        if not resolved.is_relative_to(self.runs_dir.resolve(strict=True)):
            raise RunRefusedError("image_unknown", 404)
        return resolved
