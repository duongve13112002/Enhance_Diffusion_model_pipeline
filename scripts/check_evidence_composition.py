"""Check that each profile composes from its bound evidence (R2 P4a, from WP12-B2b/B2c).

For every managed ``editor-serve`` listener with a service block it runs the evidence
loaders of ``serve_editor_service``: SDXL loads its base and service reports; FLUX.2
and Qwen-Image-2.1 load the route binding and validate the private HTTP report when
the listener enables references (the ``editor-serve`` gate) or the route binds one; a
``capacity_one`` Qwen listener is admitted from its base report alone. Every Images
Edit route then loads its served evidence with the correction-side checks. It prints
one line per check and exits 1 on any failure. It loads no model, starts no service and
makes no network call, but it hashes every bound artifact, so a Qwen or FLUX listener
re-hashes its full component set.

``OK`` means the evidence binds, not that ``editor-serve`` will start. The checker skips
what ``editor-serve`` checks after the binding: the final checks of
``flux_service_from_settings`` and ``qwen21_service_from_settings`` (service id, base
URL, bound report digests, package labels, ``max_concurrent_requests`` and the FLUX
reference caps), the SDXL capability checks of ``editor_service_from_settings``,
host resource admission, host-set validation, inbound security and credentials, GPU
leases and worker start.

Run it with the checkout's own source on ``PYTHONPATH``; it refuses another
``image_correction`` installation.

Usage: python scripts/check_evidence_composition.py [--project-root <root>] <profile>...
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import image_correction
from image_correction.config import load_runtime_settings, resolve_runtime_settings
from image_correction.external_openai_services import openai_images_config_from_settings
from image_correction.flux2_private_http import validate_flux_http_report
from image_correction.managed_service_server import _load_editor_capabilities
from image_correction.private_flux_evaluation import load_flux_route_binding
from image_correction.qwen21_capacity_one import load_qwen21_capacity_one_binding
from image_correction.qwen21_qualification import (
    load_qwen21_route_binding,
    validate_qwen21_http_report,
)

ROOT = Path(__file__).resolve().parents[1]
# Bounded diagnostic text per failed check (the errors are already redacted).
_MAX_ERROR_CHARACTERS = 200


def listener_settings(loaded: Any, local: Any, root: Path) -> Any:
    """Resolve the profile with ``editor.local`` bound to one listener, as editor-serve does."""

    settings = loaded.settings
    return resolve_runtime_settings(
        settings.model_copy(update={"editor": settings.editor.model_copy(update={"local": local})}),
        root,
    )


def _http_report_required(local: Any, route: Any) -> bool:
    """``editor-serve`` validates the HTTP report whenever references are enabled.

    A route that binds a report is checked as well, so a stale bound report never
    passes silently. A references-enabled listener without one fails, as in serve.
    """

    return bool(local.reference_evaluation_enabled) or bool(
        route is not None and route.http_evidence_path
    )


def check_listener(resolved: Any, loaded: Any, name: str, local: Any) -> str:
    """The capability one listener composes to; raises when its evidence does not bind."""

    route = loaded.settings.editor.services.get(name)
    if local.backend == "sdxl_inpainting":
        return str(_load_editor_capabilities(resolved, local, local.service).capability_id)
    if local.backend == "flux2_klein_native_mask":
        binding = load_flux_route_binding(resolved, name)
        result = str(binding.capabilities.capability_id)
        if _http_report_required(local, route):
            validate_flux_http_report(resolved, binding)
            result += " +http"
        return result
    if local.backend == "qwen_image_2_1" and local.concurrency_mode == "capacity_one":
        one = load_qwen21_capacity_one_binding(resolved, name)
        return (
            f"{one.capabilities.capability_id} capacity_one {one.source_width}x{one.source_height}"
        )
    if local.backend == "qwen_image_2_1":
        qwen = load_qwen21_route_binding(resolved, name)
        result = str(qwen.capabilities.capability_id)
        if _http_report_required(local, route):
            validate_qwen21_http_report(resolved, qwen)
            result += " +http"
        return result
    raise ValueError(f"unknown editor backend {local.backend}")


def check_route(loaded: Any, route_id: str) -> str:
    config = openai_images_config_from_settings(loaded, route_id)
    return str(config.capability_evidence.evidence_revision)


def _failure(error: Exception) -> str:
    return f"FAILED {type(error).__name__} {str(error)[:_MAX_ERROR_CHARACTERS]}"


def check_profile(
    root: Path,
    profile: str,
    *,
    emit: Callable[[str], None] = print,
) -> int:
    """Emit one line per listener and Images Edit route; return the failure count."""

    loaded = load_runtime_settings(root / profile, root)
    editor = loaded.settings.editor
    failures = 0
    for name, local in editor.local_services.items():
        if local.service is None:
            continue
        try:
            resolved = listener_settings(loaded, local, root)
            emit(f"{profile} listener {name} OK {check_listener(resolved, loaded, name, local)}")
        except Exception as error:  # Report every listener, then fail the run.
            failures += 1
            emit(f"{profile} listener {name} {_failure(error)}")
    for route_id in editor.openai_images_routes or {}:
        try:
            emit(f"{profile} route {route_id} OK {check_route(loaded, route_id)}")
        except Exception as error:  # Report every route, then fail the run.
            failures += 1
            emit(f"{profile} route {route_id} {_failure(error)}")
    return failures


def require_checkout_source(root: Path) -> None:
    """Refuse an ``image_correction`` that is not this checkout's ``src`` package."""

    origin = Path(image_correction.__file__).resolve()
    if not origin.is_relative_to((root / "src" / "image_correction").resolve()):
        raise RuntimeError(f"image_correction is imported from {origin}, not {root / 'src'}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-root", type=Path, default=ROOT)
    parser.add_argument("profiles", nargs="+")
    args = parser.parse_args(argv)
    root = args.project_root.resolve()
    try:
        require_checkout_source(root)
    except RuntimeError as error:
        print(f"ERROR {error}")
        return 2
    failures = 0
    for profile in args.profiles:
        try:
            failures += check_profile(root, profile)
        except Exception as error:  # A profile that does not load fails the run.
            failures += 1
            print(f"{profile} profile {_failure(error)}")
    print("failures", failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
