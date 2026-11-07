"""A count item whose span also covers its entity requirement never crashes request building.

"3 cats" over "cats" is the normal planner output: the model's one counted item spans the whole
count phrase, so it overlaps the COUNT requirement and the ENTITY requirement inside it. The
reading is the COUNT requirement's; no other kind may receive it (T-LANG-MODEL-FIRST G2).
"""

from __future__ import annotations

from typing import Any

import pytest

from image_correction.audit_plan import RequirementKind
from image_correction.generation_acceptance import build_generation_verification_request
from image_correction.language_fields import ledger_count_readings
from image_correction.requirement_ledger import (
    LanguageCountRecord,
    LanguageFieldsRecord,
    LanguageItemRecord,
)
from tests.unit.generation_acceptance_doubles import count_ledger, generation_candidate

# (language tag, prompt, ENTITY excerpt, COUNT excerpt, attribute excerpt)
PROMPTS = [
    ("en", "Two horses with black fur.", "horses", "Two horses", "horses with black fur"),
    ("vi", "Hai con ngựa lông đen.", "ngựa", "Hai con ngựa", "ngựa lông đen"),
    ("de", "Zwei Pferde mit schwarzem Fell.", "Pferde", "Zwei Pferde", "Pferde mit schwarzem Fell"),
    ("zh", "两匹黑毛的马。", "马", "两匹黑毛的马", "黑毛的马"),
    ("ar", "حصانان بفراء أسود.", "حصانان", "حصانان", "حصانان بفراء أسود"),
]


def fielded(ledger: Any, *, whole_count_phrase: bool) -> Any:
    """Test-only: the ledger as minted under ``language_fields: required``, one counted item."""

    count = next(item for item in ledger.requirements if item.kind is RequirementKind.COUNT)
    start, end = count.source.start, count.source.end
    item = LanguageItemRecord(
        item=0,
        segment=0,
        status="ok",
        count=LanguageCountRecord(
            basis="total",
            value=2,
            unit="single",
            digit_bound=False,
            start=start,
            end=end if whole_count_phrase else start + 1,
        ),
    )
    record = LanguageFieldsRecord(
        max_quote_characters=64, language=("en",), items=(item,), shapes=()
    )
    return ledger.model_copy(update={"language_fields": record})


def request_of(prompt: str, ledger: Any) -> Any:
    return build_generation_verification_request(
        job_id="job-1",
        candidate=generation_candidate(),
        ledger=ledger,
        original_prompt=prompt,
        references=(),
        planner_provider_id="qwen",
        planner_model_id="qwen-test",
    )


@pytest.mark.parametrize(("tag", "prompt", "entity", "count", "attribute"), PROMPTS)
def test_a_count_item_over_its_entity_requirement_builds_a_request(
    tag: str, prompt: str, entity: str, count: str, attribute: str
) -> None:
    items = [("entity", entity), ("count", count)]
    if attribute not in {entity, count}:
        items.append(("attribute", attribute))
    text, ledger = count_ledger(prompt, items)
    ledger = fielded(ledger, whole_count_phrase=True)
    count_requirement = next(i for i in ledger.requirements if i.kind is RequirementKind.COUNT)
    entity_requirement = next(i for i in ledger.requirements if i.kind is RequirementKind.ENTITY)
    # The reading binds to both by position (the premise of the crash)...
    readings = ledger_count_readings(ledger)
    assert count_requirement.id in readings and entity_requirement.id in readings
    # ... and the request still builds: only the COUNT row carries it.
    request = request_of(text, ledger)
    rows = {row.requirement_id: row for row in request.requirements}
    assert rows[count_requirement.id].count_reading is not None
    assert rows[count_requirement.id].count_reading.value == 2
    for row in request.requirements:
        if row.requirement_id != count_requirement.id:
            assert row.count_reading is None, tag


def test_a_numeral_only_span_still_reads_for_the_count_row() -> None:
    text, ledger = count_ledger()
    ledger = fielded(ledger, whole_count_phrase=False)
    request = request_of(text, ledger)
    readings = [row for row in request.requirements if row.count_reading is not None]
    assert [row.requirement_id for row in readings] == [
        next(i.id for i in ledger.requirements if i.kind is RequirementKind.COUNT)
    ]
