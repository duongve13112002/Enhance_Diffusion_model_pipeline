"""Explicit acceptance criteria recorded by live qualification reports."""

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt


class QualificationCriteria(BaseModel):
    """Quality and resource choices belong to the profile that runs qualification."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    vram_return_tolerance_mib: StrictInt = Field(ge=0)
    empty_mask_max_mae: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    outside_mask_max_mae: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    edit_region_min_mae: StrictFloat = Field(gt=0.0, allow_inf_nan=False)


def qualification_from_runtime(resolved: object) -> QualificationCriteria:
    """Refuse an absent qualification profile; never select criteria at the call site."""

    settings = getattr(resolved, "settings", None)
    return QualificationCriteria.model_validate(getattr(settings, "qualification", None))
