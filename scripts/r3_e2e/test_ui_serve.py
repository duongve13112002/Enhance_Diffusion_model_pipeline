"""Entry of the R3 test UI (R-267, decision 542): serve the page, or export the user's labels.

``serve`` starts only the loopback page. It starts no model or service: every run drives the
already running ``correction-serve`` listener(s) named by the chosen profile's client files,
through the same driver (``run_generation_e2e.run_plan``) and evidence layout as a command-line
run, one case per run under ``<runs_subdir>/runs/<run id>/case-1``. A user-uploaded edit source is
not a registered set, so the source-approval check of the command line (decision 485) does not
apply; the digest of the uploaded bytes is bound in the case row like any other source. A catalog
entry's ``edit_route`` decides where an edit goes: the correction service (source only) or the
generation pipeline (source and references, the round kit's shape).

``export-labels`` writes a verdict file for one run from the labels the page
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
from typing import Any, Final, cast

_DRIVER_MODULE: Final = "run_generation_e2e"
_DRIVER_FILE: Final = "run_generation_e2e.py"
_REGISTERED_SET: Final = (
    "R3 test UI run (R-267): a prompt entered on the page, not a registered set"
)
CASE_ID: Final = "case-1"
# The quote mode of an edit sent through the generation pipeline (beside ``generate``, ``edit``).
_PIPELINE_EDIT: Final = "pipeline_edit"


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


def _stopping_reasons(row: Mapping[str, Any], reasons: Sequence[Any]) -> list[Any]:
    """The stages' own codes first (the job, its planner, its correction), then the deliverable's;
    the run record keeps a bounded number of them."""

    planner, correction = row.get("planner_attribution"), row.get("correction")
    codes = [
        row.get("reason_code"),
        planner.get("untrusted_reason") if isinstance(planner, Mapping) else None,
        correction.get("reason") if isinstance(correction, Mapping) else None,
        *reasons,
    ]
    return list(dict.fromkeys(code for code in codes if isinstance(code, str)))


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


def generation_case_allow_cloud(profile: Any, settings: Any) -> bool | None:
    """The ``allow_cloud`` of the plan case, derived from the loaded generation runtime profile.

    The driver reads an explicit ``true`` as "this case may spend a hosted Gemini generation" and
    skips it when the Gemini success budget cannot cover ``n``. The catalog entry's
    ``allow_cloud`` is wider: it is also the permission for the Claude paid surfaces (decision
    755). So an explicit ``true`` goes into the case only when the profile has an enabled Gemini
    generator, which needs it. Otherwise ``null`` takes the profile's own default, as the
    pre-registered GPU plans do; a profile whose default is not cloud cannot carry the entry's
    permission that way, and the leg is refused rather than run without it.
    """

    if profile.allow_cloud is not True:
        return False
    if settings.enabled_gemini_generators():
        return True
    if settings.generation_pipeline.admission.default_allow_cloud is not True:
        raise UiBackendError("generation_default_cloud_off")
    return None


def generation_plan_document(
    driver: ModuleType,
    profile: Any,
    *,
    case_id: str,
    prompt: str,
    output_root: str,
    allow_cloud: bool | None,
) -> dict[str, Any]:
    return _pipeline_plan(
        driver,
        profile,
        output_root,
        {
            "case_id": case_id,
            "prompt": prompt,
            "n": profile.images,
            "generator_id": profile.generator_id,
            "seed": profile.seed,
            "allow_cloud": allow_cloud,
            "aspect_ratio": profile.aspect_ratio,
            "size": profile.size,
        },
    )


def _pipeline_plan(
    driver: ModuleType, profile: Any, output_root: str, case: Mapping[str, Any]
) -> dict[str, Any]:
    return {
        "schema": driver.PLAN_SCHEMA,
        **_numbers(profile, output_root),
        "gemini_success_budget": profile.success_budget,
        "cases": [dict(case)],
    }


def pipeline_edit_plan_document(
    driver: ModuleType,
    profile: Any,
    *,
    case_id: str,
    prompt: str,
    output_root: str,
    source: Any,
    references: Sequence[Any],
    keep_unchanged: bool | None = None,
) -> dict[str, Any]:
    """One edit sent to the generation pipeline as the round kit sends it: source first, then the
    references with their labels. The entry's ``images``, ``seed`` and geometry belong to its
    generation stage; an edit keeps the source's own geometry and is one image."""

    def image(item: Any) -> dict[str, Any]:
        return {"path": item.path, "sha256": item.sha256, "media_type": item.media_type}

    return _pipeline_plan(
        driver,
        profile,
        output_root,
        {
            "case_id": case_id,
            "prompt": prompt,
            # Protocol-bound: the pipeline serves an input image with exactly one candidate.
            "n": 1,
            "generator_id": profile.generator_id,
            "seed": None,
            # Explicit: a cloud comparison of the references needs the request's own permission.
            "allow_cloud": profile.allow_cloud,
            "aspect_ratio": None,
            "size": None,
            "input_image": image(source),
            "user_references": [
                {
                    **image(item),
                    "label": item.label,
                    "allow_cloud_comparison": profile.reference_cloud_comparison,
                }
                for item in references
            ],
            **_restore_choice(keep_unchanged),
        },
    )


def _restore_choice(keep_unchanged: bool | None) -> dict[str, bool]:
    """The page's restore choice, left out when the user made none (the profile then decides)."""

    return {} if keep_unchanged is None else {"keep_unchanged": keep_unchanged}


def _check_ocr_owner(paths: Any, profile: Any, resolved: Any, config: Path) -> None:
    """Refuse a runtime profile with a window share whose Claude text reader spends outside it.

    The OCR service books its Claude calls through the ``owner_profile`` of its own file. Unless
    that names this runtime profile, those calls carry no share tag and pass the share's cap."""

    from image_correction.config import ConfigurationError
    from image_correction.ocr_settings import load_ocr_service_settings
    from image_correction.paths import resolved_path_key
    from image_correction.vlm_provider_ids import PROVIDER_CLAUDE

    settings = resolved.settings
    claude, text = settings.claude, settings.text_verification
    reads_with_claude = text is not None and any(
        reader.reader_id == PROVIDER_CLAUDE for reader in text.readers
    )
    if claude is None or claude.ledger.window_share is None or not reads_with_claude:
        # An entry with two runtime profiles may need the file for the other one.
        one_runtime = profile.edit_runtime_profile == profile.generation_runtime_profile
        if profile.ocr_service_profile is not None and one_runtime:
            raise UiBackendError("ocr_service_profile_unused")
        return
    if profile.ocr_service_profile is None:
        raise UiBackendError("ocr_owner_unknown")
    try:
        owner = load_ocr_service_settings(
            paths.resolve(
                profile.ocr_service_profile, approved_directories={"configs"}, require_exists=True
            ),
            paths.root,
        ).ocr_claude_owner
    except (ConfigurationError, OSError, ValueError):
        raise UiBackendError("ocr_service_profile_invalid") from None
    if owner is None or resolved_path_key(owner.profile) != resolved_path_key(config):
        raise UiBackendError("ocr_owner_other_profile")


def edit_plan_document(
    driver: ModuleType,
    profile: Any,
    *,
    case_id: str,
    prompt: str,
    output_root: str,
    source_path: str,
    source_sha256: str,
    keep_unchanged: bool | None = None,
) -> dict[str, Any]:
    return {
        "schema": driver.EDIT_PLAN_SCHEMA,
        **_numbers(profile, output_root),
        "provider_profile_id": profile.edit_provider_profile_id,
        "policy": {**profile.edit_policy, **_restore_choice(keep_unchanged)},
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

    async def submit(self, **call: Any) -> Any:
        result = await self._inner.submit(**call)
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

    async def outputs(self, actor_id: str, job_id: str, *, diagnostics: bool = False) -> Any:
        outputs = await self._inner.outputs(actor_id, job_id, diagnostics=diagnostics)
        self.details[job_id] = await self._inner.details(job_id, restoration=True)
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

    def accepts_references(self, profile: Any) -> bool:
        """The correction service's HTTP edit carries a source only; the pipeline takes both."""

        from image_correction.test_ui.settings import ROUTE_PIPELINE

        return bool(profile.edit_route == ROUTE_PIPELINE)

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
        from image_correction.test_ui.settings import EDIT_FLOWS, ROUTE_PIPELINE

        providers: set[str] = set()
        restore_refused = False
        generates = "generation" in profile.flows or "generate_edit" in profile.flows
        edits = bool(EDIT_FLOWS & set(profile.flows))
        pipeline_edit = edits and profile.edit_route == ROUTE_PIPELINE
        try:
            if generates or pipeline_edit:
                resolved, config = self._resolved(profile, profile.generation_runtime_profile)
                pipeline = resolved.settings.generation_pipeline
                if pipeline is None or not pipeline.enabled:
                    return ProfileStatus("generation_pipeline_disabled", frozenset())
                load_generation_http_client_settings(self._paths, profile.generation_client_config)
                if generates:
                    generation_case_allow_cloud(profile, resolved.settings)
                if pipeline_edit:
                    correction = pipeline.correction
                    if correction is None or correction.mode != "after_generation":
                        return ProfileStatus("edit_needs_after_generation", frozenset())
                    if profile.max_reference_images > correction.max_reference_images:
                        return ProfileStatus("reference_limit_above_runtime", frozenset())
                    routes = resolved.settings.correction
                    restore_refused = routes is not None and bool(
                        routes.keep_unchanged_refusing_routes
                    )
                _check_ocr_owner(self._paths, profile, resolved, config)
                leg = runtime_paid_providers(resolved.settings, cloud_requested=profile.allow_cloud)
                if not cloud_permitted(leg, profile.allow_cloud, resolved.settings):
                    return ProfileStatus("cloud_not_allowed", frozenset())
                providers |= leg
            if edits and not pipeline_edit:
                resolved, config = self._resolved(profile, profile.edit_runtime_profile)
                correction = resolved.settings.correction
                pipeline = resolved.settings.generation_pipeline
                if correction is None or not correction.service.enabled:
                    return ProfileStatus("correction_service_disabled", frozenset())
                if pipeline is not None and pipeline.enabled:
                    return ProfileStatus("edit_plan_needs_correction_profile", frozenset())
                if correction.review.mode != "automatic":
                    return ProfileStatus("edit_review_mode_not_automatic", frozenset())
                restore_refused = bool(correction.keep_unchanged_refusing_routes)
                load_correction_http_client_settings(self._paths, profile.edit_client_config)
                _check_ocr_owner(self._paths, profile, resolved, config)
                edit_cloud = profile.edit_allows_cloud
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
        return ProfileStatus(None, frozenset(providers), restore_choice_refused=restore_refused)

    def _outcome(
        self, run_id: str, case_id: str, exit_code: int, *, stage_reasons: bool = False
    ) -> Any:
        """``stage_reasons``: also name what stopped a run that did not pass (a ``pipeline`` entry),
        so a call the full window share refused is shown as such and not as a poor image. A request
        the service refused to take always names its reason: there is no result to explain."""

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
        if (stage_reasons or row.get("status") == "submit_refused") and not passed:
            reasons = _stopping_reasons(row, reasons if isinstance(reasons, list) else [])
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
        def document(settings: Any) -> dict[str, Any]:
            return generation_plan_document(
                self._driver,
                profile,
                case_id=case_id,
                prompt=prompt,
                output_root=self._runs_root,
                allow_cloud=generation_case_allow_cloud(profile, settings),
            )

        return await self._run_pipeline(profile, run_id, case_id, document)

    async def _run_pipeline(
        self,
        profile: Any,
        run_id: str,
        case_id: str,
        plan_document: Callable[[Any], dict[str, Any]],
    ) -> Any:
        """One case on the generation service: a generation, or an edit of an input image."""

        from image_correction.reviewed_authorizations import runtime_config_sha256
        from image_correction.test_ui.settings import ROUTE_PIPELINE

        driver = self._driver
        resolved, config = self._resolved(profile, profile.generation_runtime_profile)
        pipeline = resolved.settings.generation_pipeline
        if pipeline is None or not pipeline.enabled:
            raise UiBackendError("generation_pipeline_disabled")
        document = plan_document(resolved.settings)
        plan = driver.parse_plan(document)
        runtime_sha = runtime_config_sha256(resolved)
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
        return self._outcome(
            run_id, case_id, code, stage_reasons=profile.edit_route == ROUTE_PIPELINE
        )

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
        self,
        profile: Any,
        *,
        run_id: str,
        case_id: str,
        prompt: str,
        source: Any,
        references: Sequence[Any] = (),
        keep_unchanged: bool | None = None,
    ) -> Any:
        if self.accepts_references(profile):

            def pipeline_document(_settings: Any) -> dict[str, Any]:
                return pipeline_edit_plan_document(
                    self._driver,
                    profile,
                    case_id=case_id,
                    prompt=prompt,
                    output_root=self._runs_root,
                    source=source,
                    references=references,
                    keep_unchanged=keep_unchanged,
                )

            return await self._run_pipeline(profile, run_id, case_id, pipeline_document)
        if references:
            raise UiBackendError("references_not_supported")
        return await self._correction_edit(
            profile,
            run_id=run_id,
            case_id=case_id,
            prompt=prompt,
            source=source,
            keep_unchanged=keep_unchanged,
        )

    async def _correction_edit(
        self,
        profile: Any,
        *,
        run_id: str,
        case_id: str,
        prompt: str,
        source: Any,
        keep_unchanged: bool | None,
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
            keep_unchanged=keep_unchanged,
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
    """Quote only the selected flow's local, durably authorized provider windows."""
    from image_correction.config import load_runtime_settings
    from image_correction.contracts import CorrectionPolicy
    from image_correction.correction_http_client import load_correction_http_client_settings
    from image_correction.generation_http_client import (
        load_generation_http_client_settings,
        loopback_endpoint,
    )
    from image_correction.test_ui.paid_gate import Capacity, WindowReading, WindowUnreadableError
    from image_correction.test_ui.settings import ROUTE_PIPELINE

    def read(profile: Any) -> Any:
        paid = profile.paid
        if paid is None or paid.provider != "claude" or paid.window_decision is None:
            raise WindowUnreadableError
        flow = profile.flows[0]
        edit = _PIPELINE_EDIT if profile.edit_route == ROUTE_PIPELINE else "edit"
        modes = (
            ("generate", edit)
            if flow == "generate_edit"
            else ("generate" if flow == "generation" else edit,)
        )
        legs: list[WindowReading] = []
        try:
            for mode in modes:
                if mode != "edit":
                    generation_client = load_generation_http_client_settings(
                        paths, profile.generation_client_config
                    )
                    url, name = generation_client.base_url, profile.generation_runtime_profile
                else:
                    edit_client = load_correction_http_client_settings(
                        paths, profile.edit_client_config
                    )
                    url, name = edit_client.url, profile.edit_runtime_profile
                if not loopback_endpoint(url):
                    raise WindowUnreadableError
                resolved = load_runtime_settings(
                    paths.resolve(name, approved_directories={"configs"}, require_exists=True),
                    paths.root,
                )
                leg = _claude_window_leg(
                    resolved,
                    mode,
                    paid.window_decision,
                    catalog_calls=paid.calls_per_run[flow] if len(modes) == 1 else 0,
                    candidates=profile.images if mode == "generate" else None,
                    edit_rounds=(
                        CorrectionPolicy.model_validate(profile.edit_policy).max_edit_rounds
                        if mode == "edit"
                        else None
                    ),
                )
                if leg is None:
                    return WindowReading(0, 0, frozenset()) if len(modes) == 2 and legs else None
                legs.append(leg)
            first = legs[0]
            if any(leg.unit != first.unit for leg in legs):
                raise WindowUnreadableError
            capacities: dict[tuple[str, ...], Capacity] = {}
            for leg in legs:
                for capacity in leg.capacities:
                    earlier = capacities.get(capacity.key)
                    if earlier is not None:
                        capacity = Capacity(
                            capacity.key,
                            min(earlier.remaining, capacity.remaining),
                            earlier.demand + capacity.demand,
                        )
                    capacities[capacity.key] = capacity
            return WindowReading(
                sum(leg.used for leg in {item.binding: item for item in legs}.values()),
                None if any(leg.ceiling is None for leg in legs) else first.ceiling,
                frozenset({flow}),
                tuple(part for leg in legs for part in leg.binding),
                tuple(capacities.values()),
                sum(cast(int, leg.calls) for leg in legs),
                first.unit,
                # Two windows have no single figure to show; their capacities still decide.
                first.room if len({leg.binding for leg in legs}) == 1 else None,
            )
        except (OSError, ValueError, RuntimeError, LookupError, TypeError, AttributeError):
            raise WindowUnreadableError from None

    del ui
    return read


def _add_calls(roles: dict[tuple[str, str], int], more: Mapping[tuple[str, str], int]) -> None:
    for key, calls in more.items():
        roles[key] = roles.get(key, 0) + calls


def _sam_concept_calls(settings: Any) -> dict[tuple[str, str], int]:
    """The SAM concept calls one correction may book: the count route's own cap per job."""

    from image_correction.claude_settings import CLAUDE_SAM_CONCEPT_ROLE
    from image_correction.test_ui.paid_gate import WindowUnreadableError

    followups, _ = settings.merged_claude_followup_roles("edit")
    if followups is None:
        raise WindowUnreadableError
    calls = followups.get(CLAUDE_SAM_CONCEPT_ROLE, 0)
    return {("escalation", CLAUDE_SAM_CONCEPT_ROLE): calls} if calls else {}


def _correction_calls(settings: Any, grant: Any) -> dict[tuple[str, str], int] | None:
    """The calls the correction of a generated picture may book (none without that stage).

    It reuses the generation's plan and frozen references, so it only audits, verifies and reads.
    ``edit_call_demand`` states the most calls of each role of one edit, which ends in the same
    correction. ``None``: it may book calls that the profile states nowhere (never quoted low)."""

    pipeline = settings.generation_pipeline
    correction = None if pipeline is None else pipeline.correction
    if correction is None or correction.mode != "after_generation":
        return {}
    booked = [
        role for role in ("audit", "verification", "reader") if settings.claude.roles.allows(role)
    ]
    calls = _sam_concept_calls(settings)
    if not booked and not calls:
        return {}
    if grant is None or grant.edit_call_demand is None:
        return None
    stated = grant.edit_call_demand.calls()
    return calls | {("evaluation", role): stated["evaluation", role] for role in booked}


def _claude_window_leg(
    resolved: Any,
    mode: str,
    decision: str,
    *,
    catalog_calls: int,
    candidates: int | None,
    edit_rounds: int | None,
) -> Any:
    from fractions import Fraction

    from image_correction.claude_arm_manifest import (
        load_arm_job_manifest,
        load_named_primary_manifest,
    )
    from image_correction.claude_call_ledger import (
        ClaudeArmAdmission,
        claude_window_budget_hash,
        read_capacity_snapshot,
    )
    from image_correction.claude_capabilities import load_capabilities
    from image_correction.claude_settings import ArmLimits, claude_ceiling_raise_sha256
    from image_correction.claude_usd_budget import ClaudeUsdCall, price_for, worst_case_cost
    from image_correction.edit_rounds import resolve_edit_rounds
    from image_correction.paths import resolved_path_key
    from image_correction.test_ui.paid_gate import (
        Capacity,
        WindowReading,
        WindowRoom,
        WindowUnreadableError,
    )

    settings = resolved.settings
    claude = settings.claude
    if claude is None or not claude.enabled:
        return None
    escalation = claude.escalation
    budget = escalation.budget
    arm, roles, count_attempts = None, {}, 0
    grant = escalation.named_primary_roles
    edit = settings.named_edit_verification
    weight = claude.attempts_per_call
    if mode == "generate" and grant is not None and grant.authorizing_decision == decision:
        load_named_primary_manifest(resolved.project_paths, claude)
        roles = settings.named_generation_call_demand(candidates=candidates)
        correcting = _correction_calls(settings, grant)
        if correcting is None:
            return None
        _add_calls(roles, correcting)
    elif mode == _PIPELINE_EDIT:
        # The profile states what one edit may call; without that quote no edit is confirmed.
        if (
            grant is None
            or grant.authorizing_decision != decision
            or grant.edit_call_demand is None
        ):
            return None
        load_named_primary_manifest(resolved.project_paths, claude)
        roles = grant.edit_call_demand.calls()
        _add_calls(roles, _sam_concept_calls(settings))
    elif mode == "edit" and edit is not None and edit.authorizing_decision == decision:
        for slot in edit.slots:
            for key, calls in (
                (("evaluation", "planner"), slot.planner),
                (("evaluation", "audit"), slot.audit),
                (("evaluation", "reader"), sum(slot.readers.values())),
                (("evaluation", "verification"), slot.verification),
            ):
                roles[key] = max(roles.get(key, 0), calls)
    else:
        block = escalation.primary_vlm_arm
        if not block.declared or block.authorizing_decision != decision:
            return None
        if mode == "generate" and _correction_calls(settings, None) is None:
            # The arm's figure counts its own window only, never the correction's other calls.
            return None
        limits = ArmLimits.of(claude)
        load_arm_job_manifest(resolved.project_paths, block, limits)
        arm = ClaudeArmAdmission(
            decision,
            block.arm_id,
            block.max_window_calls,
            limits.sha256(),
            block.job_manifest_sha256,
            limits.ledger_path,
            limits.granted_roles,
        )
        checks = 0
        merged = settings.merged_vlm
        if merged is not None and merged.candidate_check == "structured_then_vlm":
            checks = 2 if mode == "edit" else 1
        followups, count_attempts = settings.merged_claude_check_followups(mode, candidates)
        if followups is None or count_attempts is None:
            raise WindowUnreadableError
        if mode == "edit":
            rounds = resolve_edit_rounds(edit_rounds, settings.execution.max_edit_rounds)
            edit_verifier, _ = settings.merged_claude_verifier_calls()
            followups += edit_verifier * (rounds - 1)
        roles["escalation", "merged_vlm_primary"] = max(
            catalog_calls, 1 + (block.repair_attempts or 0) + checks + followups
        )

    weighted = {key: calls * weight for key, calls in roles.items() if calls}
    attempts = sum(weighted.values()) + count_attempts
    escalation_attempts = count_attempts + sum(
        calls for (purpose, _), calls in weighted.items() if purpose == "escalation"
    )
    if not attempts:
        raise WindowUnreadableError
    capabilities = load_capabilities(resolved.project_paths, claude)
    call = ClaudeUsdCall(
        claude.model_id,
        capabilities.max_input_tokens - claude.max_output_tokens,
        claude.max_output_tokens,
        claude.inference_geo == "us",
        weight,
    )
    call_cost = worst_case_cost(price_for(budget.usd, call.model_id), call)
    usd_demand = call_cost * attempts / weight
    reading = read_capacity_snapshot(
        resolved.project_paths, claude.ledger, arm=arm, budget=budget, unpriced_call_cost=call_cost
    )
    ledger_key = ("claude", resolved_path_key(reading.path))
    entitlement: tuple[str, ...]
    if arm is None:
        scope = (*ledger_key, "named", claude.ledger.reader_window)
        entitlement = (
            claude_window_budget_hash(claude.ledger),
            claude_ceiling_raise_sha256(claude.ledger) or "",
        )
        calls, unit = attempts, "attempts"
    else:
        scope = (*ledger_key, "arm", decision)
        entitlement = (arm.arm_id, arm.limits_sha256, arm.manifest_sha256)
        calls, unit = sum(roles.values()) + count_attempts, "calls"
    rooms = []

    def add(key: tuple[str, ...], limit: int | Fraction | None, used: Any, demand: Any) -> None:
        if limit is not None and demand:
            rooms.append(Capacity(key, max(0, limit - used), demand))

    add(scope, reading.ceiling, reading.used, calls if arm is None else sum(roles.values()))
    share = reading.share
    if share is not None:
        add((*scope, "share", share.share_id), share.max_calls, share.used, calls)
    if arm is None:
        for (purpose, role), demand in weighted.items():
            if purpose == "evaluation":
                limit = getattr(claude.ledger.role_limits, role)
            else:
                limits = claude.ledger.named_escalation_role_limits
                limit = None if limits is None else limits.ceiling(role)
            if limit is None:
                raise WindowUnreadableError
            add((*scope, purpose, role), limit, reading.role_spend.get((purpose, role), 0), demand)
        if reading.evaluation_error_stop and any(key[0] == "evaluation" for key in weighted):
            add((*scope, "evaluation-error-stop"), 0, 0, 1)
    if escalation_attempts:
        caps = (budget.max_calls_per_day, budget.max_calls_per_key_per_day)
        day_limit = min((cap for cap in caps if cap is not None), default=None)
        add((*ledger_key, "rolling-day"), day_limit, reading.day_spent, escalation_attempts)
        # This check is per leg. New UI jobs have independent per-job counters.
        if reading.escalation_error_stop or (
            budget.max_calls_per_job is not None and escalation_attempts > budget.max_calls_per_job
        ):
            add((*ledger_key, "escalation-stop", mode), 0, 0, 1)
    usd = reading.usd
    assert usd is not None
    if usd.refusal is not None or (arm is None and usd.credit is None):
        add((*ledger_key, "usd-refused"), 0, 0, 1)
    add((*ledger_key, "monthly-usd", usd.month), usd.credit, usd.month_spend, usd_demand)
    add((*ledger_key, "daily-usd", usd.month), usd.allowance, usd.today_spend, usd_demand)
    room = None
    if reading.ceiling is not None and reading.window_remaining is not None:
        role = reading.smallest_role_remaining if arm is None else None
        room = WindowRoom(
            window_left=reading.window_remaining,
            window_cap=reading.ceiling,
            share_left=reading.share_remaining,
            share_cap=None if share is None else share.max_calls,
            smallest_role=None if role is None else role[0][1],
            smallest_role_left=None if role is None else role[1],
        )
    return WindowReading(
        reading.used,
        reading.ceiling,
        frozenset(),
        (*scope, decision, *entitlement, plan_sha256(budget.model_dump(mode="json"))),
        tuple(rooms),
        calls,
        unit,
        room,
    )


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
