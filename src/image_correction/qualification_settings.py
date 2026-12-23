"""Explicit acceptance criteria and fixture choices bound by qualification reports."""

from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

PositiveInt = Annotated[StrictInt, Field(gt=0)]
Text = Annotated[StrictStr, Field(min_length=1)]
# Pillow's pixel transpose operation names are wire-level operation identities.
Transpose = Literal[
    "FLIP_LEFT_RIGHT",
    "FLIP_TOP_BOTTOM",
    "ROTATE_90",
    "ROTATE_180",
    "ROTATE_270",
    "TRANSPOSE",
    "TRANSVERSE",
]


class ReferenceVariant(BaseModel):
    """One explicitly selected derivation of the source for an HTTP probe."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    label: Text
    transpose: Transpose
    role_description: Text
    subject: Text


class QualificationFixturePlan(BaseModel):
    """Required probe geometry, generated pixels and structured reference text."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    max_concurrent_rounds: PositiveInt
    minimum_fraction_floor: StrictFloat = Field(ge=0, allow_inf_nan=False)
    minimum_ab_margin_floor: StrictFloat = Field(ge=0, allow_inf_nan=False)
    partial_margin_divisor: PositiveInt
    overflow_reference_side: PositiveInt
    geometry_probe_multiples: tuple[tuple[PositiveInt, PositiveInt], ...] = Field(min_length=2)
    non_multiple_probe_shortfall_pixels: PositiveInt
    uniform_probe_fill: tuple[StrictInt, StrictInt, StrictInt]
    cap_probe_fill: tuple[StrictInt, StrictInt, StrictInt]
    invalid_geometry_divisor: PositiveInt
    reference_case_id: Text
    allowed_transfers: tuple[Text, ...] = Field(min_length=1)
    do_not_transfer: tuple[Text, ...] = Field(min_length=1)
    preservation_text: Text
    subject: Text
    role_description: Text
    region_description: Text
    reference_variants: tuple[ReferenceVariant, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def probe_is_distinguishable(self) -> Self:
        if self.minimum_fraction_floor >= 1 or self.minimum_ab_margin_floor > 1:
            # Fractions and differences of fractions have a mathematical upper bound of one.
            raise ValueError(
                "reference acceptance floors must be fractions below their attainable bounds"
            )
        if self.partial_margin_divisor <= 2:
            raise ValueError("partial mask needs a nonempty centre and an outside region")
        if self.invalid_geometry_divisor <= 1:
            raise ValueError("invalid geometry divisor must change the dimensions")
        if len(set(self.geometry_probe_multiples)) != len(self.geometry_probe_multiples):
            raise ValueError("geometry mismatch probe sizes must differ")
        for fill in (self.uniform_probe_fill, self.cap_probe_fill):
            if any(channel < 0 or channel > 255 for channel in fill):
                # RGB8 component domain, not a deployment or quality limit.
                raise ValueError("probe fill must contain RGB8 components")
        if len({variant.label for variant in self.reference_variants}) != len(
            self.reference_variants
        ):
            raise ValueError("reference variant labels must be unique")
        return self


class QualificationCriteria(BaseModel):
    """Quality and resource choices belong to the profile that runs qualification."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    vram_return_tolerance_mib: StrictInt = Field(ge=0)
    # Unanswered samples in a row that one sampler survives; 0 = the first miss fails the run.
    # Governs: the editor runners' baseline reads; the after-run reads of FLUX, Qwen-Image and
    # Images Edit; the in-run GPU reads of the FLUX and FLUX reference smokes; the in-run GPU and
    # process-tree reads of both HTTP qualifications, whose caller phases each also need an answer
    # of their own.
    # Does not govern (any number of misses is tolerated): in-run and after-run reads of the SDXL
    # smokes, the background samplers of Qwen-Image base/service, Images Edit and SAM 3, the
    # Qwen VLM smokes, and the in-run process-memory reads of the two FLUX smokes.
    max_consecutive_missed_samples: StrictInt = Field(ge=0)
    empty_mask_max_mae: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    outside_mask_max_mae: StrictFloat = Field(ge=0.0, allow_inf_nan=False)
    edit_region_min_mae: StrictFloat = Field(gt=0.0, allow_inf_nan=False)
    fixture_plan: QualificationFixturePlan


def qualification_from_runtime(resolved: object) -> QualificationCriteria:
    """Refuse an absent qualification profile; never select criteria at the call site."""

    settings = getattr(resolved, "settings", None)
    return QualificationCriteria.model_validate(getattr(settings, "qualification", None))
