"""Entry of the R3 test UI (R-267, decision 542): serve the page, or export the user's labels.

``serve`` starts only the loopback page. It starts no model or service: every run drives the
already running ``correction-serve`` listener(s) named by the chosen profile's client files,
through the same driver (``run_generation_e2e.run_plan``) and evidence layout as a command-line
run, one case per run under ``<runs_subdir>/runs/<run id>/case-1``. A user-uploaded edit source is
not a registered set, so the source-approval check of the command line (decision 485) does not
apply; the digest of the uploaded bytes is bound in the case row like any other source.

``export-labels`` writes a ``judging-user-verdicts/1`` file for one run from the labels the page
stored. It is the only path from a label to R-261.

Exit codes: 0 ok, 2 setup or refusal (one JSON line with a fixed reason), 3 unexpected error.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib.util
import json
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any, Final

_DRIVER_MODULE: Final = "run_generation_e2e"
_DRIVER_FILE: Final = "run_generation_e2e.py"
_REGISTERED_SET: Final = (
    "R3 test UI run (R-267): a prompt entered on the page, not a registered set"
)
CASE_ID: Final = "case-1"


class UiBackendError(RuntimeError):
    """A setup refusal of the backend with a fixed ``code`` (never a path or provider text)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def load_driver() -> ModuleType:
    """The command-line driver, loaded from the sibling file (scripts are not packages)."""

    existing = sys.modules.get(_DRIVER_MODULE)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(
        _DRIVER_MODULE, Path(__file__).resolve().with_name(_DRIVER_FILE)
    )
    if spec is None or spec.loader is None:
        raise UiBackendError("driver_unavailable")
    module = importlib.util.module_from_spec(spec)
    sys.modules[_DRIVER_MODULE] = module
    spec.loader.exec_module(module)
    return module


def _delivered_seed(row: Mapping[str, Any]) -> int | None:
    """The seed of the delivered candidate as the generation record states it, else None (an
    edit row has none). It is shown so a user can reproduce the image; nothing is inferred."""

    generation, deliverable = row.get("generation"), row.get("deliverable")
    if not isinstance(generation, Mapping) or not isinstance(deliverable, Mapping):
        return None
    candidates = generation.get("candidates")
    index = deliverable.get("candidate_index")
    if not isinstance(candidates, list) or type(index) is not int:
        return None
    for candidate in candidates:
        if isinstance(candidate, Mapping) and candidate.get("index") == index:
            seed = candidate.get("seed")
            return seed if type(seed) is int else None
    return None


def plan_sha256(document: Mapping[str, Any]) -> str:
    text = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _numbers(profile: Any, output_root: str) -> dict[str, Any]:
    return {
        "registered_set": _REGISTERED_SET,
        "output_root": output_root,
        "job_deadline_seconds": profile.job_deadline_seconds,
        "run_deadline_seconds": profile.run_deadline_seconds,
        "cancel_grace_seconds": profile.cancel_grace_seconds,
        "poll_interval_seconds": profile.poll_interval_seconds,
        "inter_job_cooldown_seconds": profile.inter_job_cooldown_seconds,
    }


def generation_plan_document(
    driver: ModuleType, profile: Any, *, case_id: str, prompt: str, output_root: str
) -> dict[str, Any]:
    return {
        "schema": driver.PLAN_SCHEMA,
        **_numbers(profile, output_root),
        "gemini_success_budget": profile.success_budget,
        "cases": [
            {
                "case_id": case_id,
                "prompt": prompt,
                "n": profile.images,
                "generator_id": profile.generator_id,
                "seed": profile.seed,
                "allow_cloud": profile.allow_cloud,
                "aspect_ratio": profile.aspect_ratio,
                "size": profile.size,
            }
        ],
    }


def edit_plan_document(
    driver: ModuleType,
    profile: Any,
    *,
    case_id: str,
    prompt: str,
    output_root: str,
    source_path: str,
    source_sha256: str,
) -> dict[str, Any]:
    return {
        "schema": driver.EDIT_PLAN_SCHEMA,
        **_numbers(profile, output_root),
        "provider_profile_id": profile.edit_provider_profile_id,
        "policy": dict(profile.edit_policy),
        "cases": [
            {
                "case_id": case_id,
                "prompt": prompt,
                "source_image": source_path,
                "source_sha256": source_sha256,
            }
        ],
    }


class TrackedGeneration:
    """The generation HTTP service plus the ids of the jobs this run submitted.

    It delegates every driver call unchanged; ``cancel_open`` is the shutdown path that asks the
    service to cancel any job of this run that is still going."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.job_ids: set[str] = set()
        # Decision 567: the rewritten prompt text of each job, copied while the service holds it.
        self.prompt_views: dict[str, Any] = {}

    async def submit(self, *, actor_id: str, idempotency_key: str, submission: Any) -> Any:
        result = await self._inner.submit(
            actor_id=actor_id, idempotency_key=idempotency_key, submission=submission
        )
        self.job_ids.add(result[0].job_id)
        return result

    async def get(self, actor_id: str, job_id: str) -> Any:
        job = await self._inner.get(actor_id, job_id)
        await self.capture_prompt(actor_id, job_id)
        return job

    async def capture_prompt(self, actor_id: str, job_id: str) -> None:
        """Ask the service for the text until one answer holds it; a failed ask is not an error.

        The text is only a convenience for the page: a service that does not answer, answers
        ``available: false`` or has no details route leaves the slot empty, and no other part of
        the run depends on it."""

        details = getattr(self._inner, "details", None)
        if details is None or job_id in self.prompt_views:
            return
        try:
            view = await details(actor_id, job_id)
        except Exception:
            return
        if view.available and view.job_id == job_id:
            self.prompt_views[job_id] = view

    async def cancel(self, actor_id: str, job_id: str) -> Any:
        return await self._inner.cancel(actor_id, job_id)

    async def candidate_bytes(self, actor_id: str, job_id: str, index: int) -> Any:
        return await self._inner.candidate_bytes(actor_id, job_id, index)

    async def deliverable_bytes(self, actor_id: str, job_id: str) -> Any:
        return await self._inner.deliverable_bytes(actor_id, job_id)

    async def cancel_open(self) -> int:
        return await _cancel_open(self._inner, self.job_ids)


class TrackedEdit:
    """The edit HTTP service plus the job ids it submitted and each job's details document."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.job_ids: set[str] = set()
        self.details: dict[str, Any] = {}

    async def submit_edit(self, *, actor_id: str, submission: Any) -> Any:
        job = await self._inner.submit_edit(actor_id=actor_id, submission=submission)
        self.job_ids.add(job.job_id)
        return job

    async def get(self, actor_id: str, job_id: str) -> Any:
        return await self._inner.get(actor_id, job_id)

    async def cancel(self, actor_id: str, job_id: str) -> Any:
        return await self._inner.cancel(actor_id, job_id)

    async def outputs(self, actor_id: str, job_id: str) -> Any:
        outputs = await self._inner.outputs(actor_id, job_id)
        self.details[job_id] = await self._inner.details(job_id)
        return outputs

    async def cancel_open(self) -> int:
        return await _cancel_open(self._inner, self.job_ids)


async def _cancel_open(inner: Any, job_ids: set[str]) -> int:
    """Cancel every submitted job that is not settled; return how many could not be reached."""

    failed = 0
    for job_id in sorted(job_ids):
        try:
            job = await inner.get("", job_id)
            if not job.terminal:
                await inner.cancel("", job_id)
        except Exception:
            failed += 1
    return failed


class DriverBackend:
    """``FlowBackend`` over the command-line driver and the two HTTP services."""

    def __init__(self, ui: Any, paths: Any, driver: ModuleType, *, root: Path) -> None:
        self._ui = ui
        self._paths = paths
        self._driver = driver
        self._ui_root = root
        self._runs_root = (root / "runs").relative_to(paths.root).as_posix()
        self._active: dict[str, Any] = {}
        self.cancel_failures = 0

    def _resolved(self, profile: Any, runtime_profile: str) -> tuple[Any, Path]:
        from image_correction.config import ConfigurationError, load_runtime_settings
        from image_correction.paths import ProjectPathError

        try:
            config = self._paths.resolve(
                runtime_profile, approved_directories={"configs"}, require_exists=True
            )
        except ProjectPathError:
            raise UiBackendError("local_profile_missing") from None
        try:
            return load_runtime_settings(config, self._paths.root), config
        except ConfigurationError:
            raise UiBackendError("runtime_profile_invalid") from None

    def profile_status(self, profile: Any) -> Any:
        """Whether every runtime and client profile a catalog entry names exists and loads, with
        what its flows need, and which paid providers the loaded profiles can spend through.

        Nothing is started and no service is contacted: this reads the profile files only. A
        profile that is missing or invalid gives a fixed reason code, never a path."""

        from image_correction.config import ConfigurationError
        from image_correction.correction_http_client import load_correction_http_client_settings
        from image_correction.generation_http_client import load_generation_http_client_settings
        from image_correction.test_ui.paid_surfaces import (
            PaidSurfaceUnreadableError,
            cloud_permitted,
            runtime_paid_providers,
        )
        from image_correction.test_ui.runs import ProfileStatus

        providers: set[str] = set()
        try:
            if "generation" in profile.flows or "generate_edit" in profile.flows:
                resolved, _config = self._resolved(profile, profile.generation_runtime_profile)
                pipeline = resolved.settings.generation_pipeline
                if pipeline is None or not pipeline.enabled:
                    return ProfileStatus("generation_pipeline_disabled", frozenset())
                load_generation_http_client_settings(self._paths, profile.generation_client_config)
                leg = runtime_paid_providers(resolved.settings, cloud_requested=profile.allow_cloud)
                if not cloud_permitted(leg, profile.allow_cloud, resolved.settings):
                    return ProfileStatus("cloud_not_allowed", frozenset())
                providers |= leg
            if "edit" in profile.flows or "generate_edit" in profile.flows:
                resolved, _config = self._resolved(profile, profile.edit_runtime_profile)
                correction = resolved.settings.correction
                pipeline = resolved.settings.generation_pipeline
                if correction is None or not correction.service.enabled:
                    return ProfileStatus("correction_service_disabled", frozenset())
                if pipeline is not None and pipeline.enabled:
                    return ProfileStatus("edit_plan_needs_correction_profile", frozenset())
                if correction.review.mode != "automatic":
                    return ProfileStatus("edit_review_mode_not_automatic", frozenset())
                load_correction_http_client_settings(self._paths, profile.edit_client_config)
                edit_cloud = profile.edit_policy.get("allow_cloud") is True
                leg = runtime_paid_providers(resolved.settings, cloud_requested=edit_cloud)
                if not cloud_permitted(leg, edit_cloud, resolved.settings):
                    return ProfileStatus("cloud_not_allowed", frozenset())
                providers |= leg
        except UiBackendError as error:
            return ProfileStatus(error.code, frozenset())
        except PaidSurfaceUnreadableError as error:
            return ProfileStatus(error.code, frozenset())
        except (ConfigurationError, OSError, ValueError):
            return ProfileStatus("client_config_invalid", frozenset())
        return ProfileStatus(None, frozenset(providers))

    def _outcome(self, run_id: str, case_id: str, exit_code: int) -> Any:
        from image_correction.test_ui.runs import StageOutcome

        case_dir = self._paths.root / self._runs_root / run_id / case_id
        try:
            row = json.loads((case_dir / "terminal.json").read_bytes())
        except (OSError, ValueError):
            row = {}
        row = row if isinstance(row, dict) else {}
        deliverable = row.get("deliverable_file")
        digest = row.get("deliverable_sha256")
        passed = (
            row.get("status") == "completed"
            and row.get("pipeline_passed") is True
            and isinstance(deliverable, str)
            and isinstance(digest, str)
        )
        final = (
            (case_dir / deliverable).relative_to(self._paths.root).as_posix() if passed else None
        )
        reasons = row.get("deliverable_reason_codes")
        return StageOutcome(
            run_id,
            exit_code,
            passed,
            final,
            digest if passed else None,
            label=row.get("deliverable_label"),
            reason_codes=tuple(reasons) if isinstance(reasons, list) else (),
            status=row.get("status"),
            seed=_delivered_seed(row),
        )

    async def generate(self, profile: Any, *, run_id: str, case_id: str, prompt: str) -> Any:
        driver = self._driver
        resolved, config = self._resolved(profile, profile.generation_runtime_profile)
        from image_correction.reviewed_authorizations import runtime_config_sha256

        document = generation_plan_document(
            driver, profile, case_id=case_id, prompt=prompt, output_root=self._runs_root
        )
        plan = driver.parse_plan(document)
        runtime_sha = runtime_config_sha256(resolved)
        pipeline = resolved.settings.generation_pipeline
        if pipeline is None or not pipeline.enabled:
            raise UiBackendError("generation_pipeline_disabled")
        service, _settings, mode = await driver._start_http_service(
            resolved,
            self._paths,
            Path(profile.generation_client_config),
            runtime_sha256=runtime_sha,
            correction=getattr(pipeline, "correction", None),
        )
        tracked = TrackedGeneration(service)
        self._active[run_id] = tracked
        try:
            environment = driver.environment_document(
                resolved,
                config_path=config.relative_to(self._paths.root),
                config_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
                runtime_config_sha256=runtime_sha,
                gpu=None,
                methods=driver.method_labels(resolved.settings),
                generation_service=mode,
            )
            code, _summary = await driver.run_plan(
                plan,
                paths=self._paths,
                service=tracked,
                claude=None,
                run_id=run_id,
                environment=environment,
                plan_sha256=plan_sha256(document),
                vlm_arm=driver.vlm_arm_from_settings(resolved.settings, generation=True),
            )
            await self._store_prompt_text(run_id, case_id, tracked)
        finally:
            try:
                self.cancel_failures += await tracked.cancel_open()
            finally:
                self._active.pop(run_id, None)
                await service.aclose()
        return self._outcome(run_id, case_id, code)

    async def _store_prompt_text(
        self, run_id: str, case_id: str, tracked: TrackedGeneration
    ) -> None:
        """Copy held text for the exact job the driver saved for this case."""

        from image_correction.test_ui.documents import read_document
        from image_correction.test_ui.prompt_texts import PromptTextStore

        case_dir = self._paths.root / self._runs_root / run_id / case_id
        receipt = read_document(case_dir / "job.json")
        job_id = receipt.get("job_id") if isinstance(receipt, dict) else None
        if not isinstance(job_id, str) or job_id not in tracked.job_ids:
            return
        await tracked.capture_prompt("", job_id)
        view = tracked.prompt_views.get(job_id)
        if view is None:
            return
        try:
            PromptTextStore(self._ui_root).write(
                run_id,
                case_id,
                job_id=job_id,
                generator_prompt=view.generator_prompt,
                enhanced_prompt=view.enhanced_prompt,
                requirements=view.requirements,
                requirements_omitted=view.requirements_omitted,
            )
        except (OSError, ValueError):
            # A convenience copy: a full disk or an unstorable text never fails the run.
            return

    async def edit(
        self, profile: Any, *, run_id: str, case_id: str, prompt: str, source: Any
    ) -> Any:
        from image_correction.correction_http_client import (
            HttpEditService,
            load_correction_http_client_settings,
        )
        from image_correction.generation_http_client import loopback_endpoint
        from image_correction.reviewed_authorizations import runtime_config_sha256

        driver = self._driver
        resolved, config = self._resolved(profile, profile.edit_runtime_profile)
        document = edit_plan_document(
            driver,
            profile,
            case_id=case_id,
            prompt=prompt,
            output_root=self._runs_root,
            source_path=source.path,
            source_sha256=source.sha256,
        )
        plan = driver.parse_plan(document)
        driver._require_edit_profile(resolved, None, plan)
        client_path = Path(profile.edit_client_config)
        client_settings = load_correction_http_client_settings(self._paths, client_path)
        client_file = self._paths.resolve(
            client_path, approved_directories={"configs"}, require_exists=True
        )
        service = HttpEditService.from_resolved(client_settings, resolved)
        await service.start()
        tracked = TrackedEdit(service)
        self._active[run_id] = tracked
        try:
            runtime_sha = runtime_config_sha256(resolved)
            environment = driver.environment_document(
                resolved,
                config_path=config.relative_to(self._paths.root),
                config_sha256=hashlib.sha256(config.read_bytes()).hexdigest(),
                runtime_config_sha256=runtime_sha,
                gpu=None,
                methods=driver.method_labels(resolved.settings),
                generation_service={
                    "mode": "http_edit",
                    "contract": client_settings.contract,
                    "base_url": client_settings.url,
                    "authenticated": client_settings.api_key_file is not None,
                    "client_config": client_file.relative_to(self._paths.root).as_posix(),
                    "client_config_sha256": hashlib.sha256(client_file.read_bytes()).hexdigest(),
                    "service_id": client_settings.expected_service_id,
                    # ``start()`` refused any service whose reported profile digest differs from
                    # this runtime profile's, so reaching here means they are equal.
                    "server_runtime_config_sha256": service.served_config_sha256,
                    "local_runtime_config_sha256": runtime_sha,
                    "profile_digest_match": service.served_config_sha256 == runtime_sha,
                },
            )
            claude = (
                driver._claude_counter(resolved) if loopback_endpoint(client_settings.url) else None
            )
            code, _summary = await driver.run_plan(
                plan,
                paths=self._paths,
                service=tracked,
                claude=claude,
                run_id=run_id,
                environment=environment,
                plan_sha256=plan_sha256(document),
                vlm_arm=driver.vlm_arm_from_settings(resolved.settings),
            )
            self._write_details(run_id, case_id, tracked)
        finally:
            try:
                self.cancel_failures += await tracked.cancel_open()
            finally:
                self._active.pop(run_id, None)
                await service.aclose()
        return self._outcome(run_id, case_id, code)

    def _write_details(self, run_id: str, case_id: str, tracked: TrackedEdit) -> None:
        """Store the service's read-only details beside the case row (not part of any digest)."""

        case_dir = self._paths.root / self._runs_root / run_id / case_id
        if not case_dir.is_dir() or not tracked.details:
            return
        (job_id,) = list(tracked.details)[:1]
        from image_correction.test_ui.documents import encode_document

        # ASCII JSON: a lone surrogate in a service text is kept as its escape, not a crash.
        with (case_dir / "details.json").open("xb") as handle:
            handle.write(encode_document(tracked.details[job_id]))

    async def cancel_all(self) -> None:
        for tracked in list(self._active.values()):
            self.cancel_failures += await tracked.cancel_open()

    async def aclose(self) -> None:
        self._active.clear()


def make_window_reader(ui: Any, paths: Any) -> Any:
    """Read a profile's provider window from the ledger on THIS host; anything else is refused.

    The ledger lives on the service host. A profile whose services are not both on loopback has
    a ledger this process cannot read, so the reader raises (fail closed)."""

    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.config import ConfigurationError, load_runtime_settings
    from image_correction.correction_http_client import load_correction_http_client_settings
    from image_correction.generation_http_client import (
        load_generation_http_client_settings,
        loopback_endpoint,
    )
    from image_correction.test_ui.paid_gate import WindowReading, WindowUnreadableError

    def read(profile: Any) -> Any:
        paid = profile.paid
        if paid is None or paid.provider != "claude" or paid.window_decision is None:
            raise WindowUnreadableError
        try:
            edit = load_correction_http_client_settings(paths, profile.edit_client_config)
            generation = load_generation_http_client_settings(
                paths, profile.generation_client_config
            )
            if not (loopback_endpoint(edit.url) and loopback_endpoint(generation.base_url)):
                raise WindowUnreadableError
            named = _named_window_reading(profile, paths, paid.window_decision)
            if named is not None:
                return named
            resolved = load_runtime_settings(
                paths.resolve(
                    profile.edit_runtime_profile,
                    approved_directories={"configs"},
                    require_exists=True,
                ),
                paths.root,
            )
            claude = resolved.settings.claude
            if claude is None or not claude.enabled:
                raise WindowUnreadableError
            status = ClaudeCallLedger(resolved.project_paths, claude.ledger).arm_window_status(
                paid.window_decision
            )
        except WindowUnreadableError:
            raise
        except (ConfigurationError, OSError, ValueError, RuntimeError, LookupError):
            raise WindowUnreadableError from None
        if status is None:
            return None
        # A decision-keyed primary-arm window covers every flow (its rules predate decision 755).
        return WindowReading(
            int(status.used), None if status.ceiling is None else int(status.ceiling), _ALL_FLOWS
        )

    del ui
    return read


# Protocol-bound: the flow names of the test UI (decision 542) and the one flow a decision-755
# named primary window covers (its manifest admits mode "generate" only, C10).
_ALL_FLOWS = frozenset({"generation", "edit", "generate_edit"})
_NAMED_PRIMARY_FLOWS = frozenset({"generation"})


def _named_window_reading(profile: Any, paths: Any, decision: str) -> Any:
    """The decision-755 named window of the GENERATION runtime profile, or ``None`` when that
    profile grants no named primary role under ``decision`` (the arm path then reads its window).

    The window is the profile's own ledger file (``reader_window``); a closed window, or a new
    window whose predecessor is not closed, raises (the caller refuses the run, C1)."""

    from image_correction.claude_call_ledger import ClaudeCallLedger
    from image_correction.config import load_runtime_settings
    from image_correction.test_ui.paid_gate import WindowReading

    if "generation" not in profile.flows and "generate_edit" not in profile.flows:
        return None
    resolved = load_runtime_settings(
        paths.resolve(
            profile.generation_runtime_profile,
            approved_directories={"configs"},
            require_exists=True,
        ),
        paths.root,
    )
    claude = resolved.settings.claude
    if claude is None or not claude.enabled:
        return None
    grant = claude.escalation.named_primary_roles
    if grant is None or grant.authorizing_decision != decision:
        return None
    used, ceiling = ClaudeCallLedger(resolved.project_paths, claude.ledger).named_window_status()
    return WindowReading(int(used), int(ceiling), _NAMED_PRIMARY_FLOWS)


def _build(args: argparse.Namespace) -> tuple[Any, Any, Any, Any, Any, Any]:
    from image_correction.paths import ProjectPaths
    from image_correction.test_ui.labels import LabelStore
    from image_correction.test_ui.paid_gate import PaidGate
    from image_correction.test_ui.runs import RunManager
    from image_correction.test_ui.settings import load_ui_settings

    paths = ProjectPaths(args.project_root)
    ui = load_ui_settings(paths, args.config)
    root = paths.resolve(ui.runs_subdir, approved_directories={"runs"})
    root.mkdir(parents=True, exist_ok=True)
    root = paths.resolve(ui.runs_subdir, approved_directories={"runs"}, require_exists=True)
    driver = load_driver()
    labels = LabelStore(root / "labels", root / "runs", max_note_characters=ui.max_note_characters)
    return paths, ui, root, driver, labels, (PaidGate, RunManager)


def recovering_server(config: Any, on_started: Callable[[], None]) -> Any:
    """A uvicorn server that calls ``on_started`` once it holds its port, never before.

    uvicorn runs the lifespan startup first and binds afterwards; a failed bind exits before
    ``started`` is set, so ``on_started`` does not run for a process that never served."""

    import uvicorn

    class RecoveringServer(uvicorn.Server):
        async def startup(self, sockets: Any = None) -> None:
            await super().startup(sockets=sockets)
            if self.started:
                on_started()

    return RecoveringServer(config)


async def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from image_correction.test_ui.app import create_app

    paths, ui, root, driver, labels, (paid_gate_class, manager_class) = _build(args)
    driver._require_project_environment(paths)
    gate = paid_gate_class(
        make_window_reader(ui, paths), lifetime_seconds=ui.confirm_token_lifetime_seconds
    )
    root.joinpath("runs").mkdir(exist_ok=True)
    backend = DriverBackend(ui, paths, driver, root=root)
    manager = manager_class(ui, backend, gate, project_root=paths.root, root=root)
    for entry in manager.profiles():
        # Which catalog entries can run now; a fixed code per entry that cannot (no path, no text).
        print(
            json.dumps(
                {
                    "profile_id": entry["profile_id"],
                    "ready": entry["ready"],
                    "reason": entry["unready_reason"],
                }
            ),
            flush=True,
        )
    app = create_app(ui, manager, gate, labels)
    config = uvicorn.Config(
        app,
        host=ui.bind_host,
        port=ui.port,
        log_level="warning",
        access_log=False,
        server_header=False,
        lifespan="on",
    )
    # Interrupted-run recovery waits until this process owns the port: a second serve on the same
    # root that fails to bind must not mark the live process's runs interrupted.
    await recovering_server(config, manager.recover_interrupted_runs).serve()
    return 0


def _export(args: argparse.Namespace) -> int:
    paths, _ui, root, _driver, labels, _classes = _build(args)
    target = labels.export(args.run_id, root / "exports")
    print(json.dumps({"status": "ok", "export": target.relative_to(paths.root).as_posix()}))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="serve the loopback page")
    serve.add_argument(
        "--confirm-live",
        action="store_true",
        help="required: runs from the page drive real, already running services",
    )
    export = commands.add_parser("export-labels", help="write the R-261 user-verdict file")
    export.add_argument("--run-id", required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    from image_correction.config import ConfigurationError
    from image_correction.test_ui.labels import LabelRefusedError

    try:
        if args.command == "export-labels":
            return _export(args)
        if not args.confirm_live:
            print(json.dumps({"status": "failed", "reason": "confirm_live_required"}))
            return 2
        return asyncio.run(_serve(args))
    except LabelRefusedError as error:
        print(json.dumps({"status": "failed", "reason": error.code}))
        return 2
    except UiBackendError as error:
        print(json.dumps({"status": "failed", "reason": error.code}))
        return 2
    except (ConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "test_ui_setup"}))
        return 2
    except RuntimeError as error:
        # The class name only: a message may carry a path or a provider detail.
        print(json.dumps({"status": "error", "error_class": type(error).__name__}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
