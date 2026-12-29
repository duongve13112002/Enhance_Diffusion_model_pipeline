"""Composition root of the generation job pipeline.

The correction service and the CLI never import the generation pipeline: both are inside the
qualified evidence scopes, whose implementation hashes bind qualified routes. This module is
outside every scope. :func:`install` registers the pipeline's app extension and its
``generation-run`` command with them, and :func:`main` is the process entry point
(``python -m image_correction`` and the ``image-correction`` script) that installs first.
An enabled ``generation_pipeline`` without this installation is a setup error, not a missing
route set (``generation_entry_not_loaded``).
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from .cli import (
    _require_project_environment,
    register_command_extension,
)
from .cli import (
    main as cli_main,
)
from .config import ConfigurationError, load_runtime_settings
from .correction_production import (
    GENERATION_PIPELINE_EXTENSION,
    CorrectionProductionError,
    ProductionAppContext,
    register_production_app_extension,
)

if TYPE_CHECKING:
    from .generation_pipeline import GenerationCorrector, GenerationPipelineService


# Protocol-bound: the version of the generation-jobs HTTP contract this build serves (the
# pipeline's ``REQUEST_CONTRACT``; this module imports the pipeline lazily).
GENERATION_CONTRACT: Final = "generation-jobs/2"


def _corrector(context: ProductionAppContext) -> GenerationCorrector | None:
    """The in-process correction adapter when the profile asks for generate-then-correct,
    built over this app's own dispatcher and store (``None`` while correction is off)."""

    from .config import generation_correction_output_root
    from .generation_correction import InProcessGenerationCorrector

    pipeline = context.resolved.settings.generation_pipeline
    correction = None if pipeline is None else pipeline.correction
    if pipeline is None or correction is None or correction.mode != "after_generation":
        return None
    state = context.app.state
    dispatcher = getattr(state, "correction_dispatcher", None)
    runtime = getattr(state, "correction_runtime", None)
    if dispatcher is None or runtime is None:
        raise CorrectionProductionError("correction_not_wired")
    return InProcessGenerationCorrector(
        dispatcher=dispatcher,
        store=runtime.store,
        settings=correction,
        output_root=generation_correction_output_root(pipeline.store.artifact_root),
    )


def _identity(context: ProductionAppContext, service: GenerationPipelineService) -> dict[str, Any]:
    """The service identity a client records beside its evidence: which listener and runtime
    profile produced a job, which correction route the pipeline is wired to and which
    optional request fields it refuses by name."""

    settings = context.resolved.settings
    pipeline = settings.generation_pipeline
    correction = None if pipeline is None else pipeline.correction
    listener = settings.correction
    return {
        "contract": GENERATION_CONTRACT,
        "service_id": None if listener is None else listener.service.service_id,
        "config_sha256": context.config_sha256,
        "correction_mode": None if correction is None else correction.mode,
        "correction_provider_profile_id": (
            None if correction is None else correction.provider_profile_id
        ),
        "unsupported_fields": list(service.unsupported_request_fields),
    }


def mount_generation_pipeline(context: ProductionAppContext) -> None:
    """Add the generation routes when ``generation_pipeline.enabled`` (inert otherwise).

    The routes share the correction listener, its limits and its authorizer; the service
    starts and stops with the app lifespan, and no model loads before a job arrives.
    """

    from .correction_jobs_api import (
        correction_api_limits_from_runtime,
        correction_request_authorizer,
    )
    from .generation_jobs_api import mount_generation_routes
    from .generation_pipeline import StageFailureError
    from .generation_pipeline_runtime import generation_service_from_runtime
    from .image_generation import freeze_source_scope

    pipeline = context.resolved.settings.generation_pipeline
    if pipeline is not None and pipeline.enabled:
        # Decision 449: the stages build their generation client per call, so without this the
        # served-code identity would be taken at the first job, not at start. A scope that cannot
        # be hashed is a setup error.
        try:
            freeze_source_scope()
        except (ValueError, OSError, SyntaxError) as error:
            # GenerationError and UnicodeDecodeError are ValueErrors.
            raise CorrectionProductionError("generation_scope_unreadable") from error
    try:
        corrector = _corrector(context)
        service = generation_service_from_runtime(
            context.resolved,
            requirement_runtime=context.requirement_runtime,
            config_sha256=context.config_sha256,
            corrector=corrector,
        )
    except StageFailureError as error:
        raise CorrectionProductionError(error.code) from None
    if service is None:
        return
    if corrector is not None:
        # Decision 1175: only this service can say that a SOURCE is its own generated picture.
        # The correction side guards each paid debit and transport admission with this owner.
        context.app.state.correction_runtime.generated_source_check = (
            service.generated_source_current
        )
        context.app.state.correction_runtime.generated_source_guard = service.guard_generated_source
    limits = correction_api_limits_from_runtime(context.resolved)
    mount_generation_routes(
        context.app,
        service=service,
        limits=limits,
        authorize_request=correction_request_authorizer(limits, context.trusted_gateway_authorizer),
        identity=_identity(context, service),
    )


def generation_run(args: argparse.Namespace) -> int:
    from .generation_run import GenerationRunError, GenerationRunRequest, run_generation

    try:
        if not args.confirm_live:
            raise GenerationRunError("confirm_live_required")
        resolved = load_runtime_settings(args.config, args.project_root)
        _require_project_environment(resolved)
        code, summary = asyncio.run(
            run_generation(
                resolved,
                GenerationRunRequest(
                    prompt_file=args.prompt_file,
                    enhanced_prompt_file=args.enhanced_prompt_file,
                    n=args.n,
                    generator_id=args.generator_id,
                    seed=args.seed,
                    allow_cloud=args.allow_cloud,
                    idempotency_key=args.idempotency_key,
                    output_dir=args.output_dir,
                ),
            )
        )
    except GenerationRunError as error:
        print(json.dumps({"status": "failed", "reason": error.code}))
        return 2
    except (ConfigurationError, OSError, ValueError):
        print(json.dumps({"status": "failed", "reason": "generation_run_setup"}))
        return 2
    print(json.dumps(summary, ensure_ascii=False))
    return code


def install() -> None:
    """Register the generation extensions (idempotent)."""

    register_production_app_extension(GENERATION_PIPELINE_EXTENSION, mount_generation_pipeline)
    register_command_extension("generation-run", generation_run)


def main(argv: Sequence[str] | None = None) -> int:
    """Process entry point: install the generation extensions, then run the CLI."""

    install()
    return cli_main(argv)
