"""Closed protocol codes shared by the compute worker, parent and HTTP editor."""

from types import MappingProxyType

from .flux2_editor import FLUX2_FINITE_FAILURE_CODES
from .qwen21_editor import QWEN21_FINITE_FAILURE_CODES

# Protocol-bound. Backend output and setup faults are distinct from request refusals.
EDITOR_FAILURE_STATUS = MappingProxyType(
    {
        # Sorted: a frozenset iterates in hash-seed order, and the mapping order feeds test ids.
        **dict.fromkeys(sorted(FLUX2_FINITE_FAILURE_CODES | QWEN21_FINITE_FAILURE_CODES), 500),
        "invalid_request": 422,
        "invalid_image": 422,
        "invalid_mask": 422,
        "unsupported": 422,
        "prompt_too_long": 422,
        "prompt_reserved_token": 422,
        "no_exact_condition_scalar": 422,
        "invalid_condition_geometry": 422,
        "reference_geometry_exceeded": 422,
        "reference_geometry_mismatch": 422,
        "reference_size_not_multiple": 422,
        "reference_too_large": 422,
        "reference_pixel_budget_exceeded": 422,
        "condition_geometry_exceeded": 422,
        "condition_output_size_mismatch": 400,
        "request_too_large": 413,
        "resource_limited": 429,
        "output_mode_unsupported": 502,
        "invalid_output": 502,
        "output_too_large": 502,
        "setup_required": 503,
        "unsupported_precision": 503,
        "unsupported_precision_baseline": 503,
        "unsupported_runtime": 503,
        "unsupported_backend": 503,
        "capability_mismatch": 422,
        "incompatible_batch": 500,
        "lifecycle_reuse_unsupported": 500,
        "observed_condition_mismatch": 500,
        "missing_geometry_observations": 500,
        "cleanup_failed": 500,
        "runtime_failed": 500,
        "deadline_exceeded": 504,
        "out_of_memory": 507,
    }
)
