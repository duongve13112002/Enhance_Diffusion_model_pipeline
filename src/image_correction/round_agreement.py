"""Wiring of the judge-versus-user agreement to the R3 Vast round (decisions 483, 484; R-261, G14).

The A0 tools already do the statistics: ``scripts/r3_a0/agreement.py`` pairs the automatic judge's
and the user's answers per requirement and per image (``intent_met``) with exact Clopper-Pearson
bounds. They need three inputs the round does not have yet, and this module builds or checks them:

1. a rubric (images, prompts, checkable requirements) made from the registered job sets and the
   images their runs delivered;
2. the planner-verifier relation of the runs (decision 483: planning and verification are one 27B
   model, ``same_model``), copied from the runs' own records and refused when the records mix
   values, miss the field, or disagree with the relation the operator expects;
3. a complete set of user labels, because a missing label must stop the report rather than shrink
   the denominator.

Every refusal is a closed code; no path, prompt or image value is put in a message.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from image_correction.json_depth import MAX_STORED_JSON_DEPTH, JsonDepthError, loads_bounded

REQUIREMENTS_SCHEMA: Final = "r3-round-requirements/1"
RUBRIC_SCHEMA: Final = "r3-round-agreement-rubric/1"
# Protocol-bound parser limits.
MAX_REQUIREMENTS_BYTES: Final = 4_194_304
MAX_REQUIREMENTS_PER_CASE: Final = 64
MAX_REQUIREMENT_CHARACTERS: Final = 512
MAX_RECORD_DEPTH: Final = 64
_SET_KEY: Final = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
_CASE_ID: Final = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
# The two statistics whose verdict decides the option-B rule (see ``option_b_required``).
_DECIDING: Final = ("requirements", "intent_met")


class RoundAgreementError(ValueError):
    """A refused input; ``code`` is a fixed closed code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class SetImage:
    """One job of a round set: its case id, prompt and delivered image (``None`` when none)."""

    case_id: str
    prompt: str
    image_path: str | None


def image_id(set_key: str, case_id: str) -> str:
    return f"{set_key}:{case_id}"


def _reject_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        raise RoundAgreementError("requirements_duplicate_key")
    return dict(pairs)


def _reject_constant(_: str) -> Any:
    raise RoundAgreementError("requirements_not_json")


def parse_requirements(
    data: bytes, expected: Mapping[str, Sequence[str]]
) -> dict[str, dict[str, tuple[str, ...]]]:
    """The checkable requirements per set and case; ``expected`` maps each set key to its case ids.

    The file must cover exactly the expected sets and cases: a missing or an extra set or case is
    refused, and every case has at least one non-blank requirement. The lists are written from the
    prompt text before any judge run (the A0 rule); this parser checks only the shape."""

    if len(data) > MAX_REQUIREMENTS_BYTES:
        raise RoundAgreementError("requirements_too_large")
    try:
        document = loads_bounded(
            data.decode("utf-8"),
            max_depth=MAX_STORED_JSON_DEPTH,
            object_pairs_hook=_reject_duplicates,
            parse_constant=_reject_constant,
        )
    except UnicodeDecodeError:
        raise RoundAgreementError("requirements_not_utf8") from None
    except (json.JSONDecodeError, JsonDepthError):
        raise RoundAgreementError("requirements_not_json") from None
    if not isinstance(document, dict) or set(document) != {"schema", "sets"}:
        raise RoundAgreementError("requirements_keys_invalid")
    if document["schema"] != REQUIREMENTS_SCHEMA:
        raise RoundAgreementError("requirements_schema_unsupported")
    sets = document["sets"]
    if not isinstance(sets, dict) or set(sets) != set(expected):
        raise RoundAgreementError("requirements_sets_differ")
    parsed: dict[str, dict[str, tuple[str, ...]]] = {}
    for set_key, cases in sets.items():
        if _SET_KEY.fullmatch(set_key) is None or not isinstance(cases, dict):
            raise RoundAgreementError("requirements_set_invalid")
        if set(cases) != set(expected[set_key]):
            raise RoundAgreementError("requirements_cases_differ")
        parsed[set_key] = {}
        for case_id, requirements in cases.items():
            if _CASE_ID.fullmatch(case_id) is None:
                raise RoundAgreementError("requirements_case_id_invalid")
            if (
                not isinstance(requirements, list)
                or not 1 <= len(requirements) <= MAX_REQUIREMENTS_PER_CASE
                or any(
                    not isinstance(text, str)
                    or not text.strip()
                    or len(text) > MAX_REQUIREMENT_CHARACTERS
                    for text in requirements
                )
                or len(set(requirements)) != len(requirements)
            ):
                raise RoundAgreementError("requirements_list_invalid")
            parsed[set_key][case_id] = tuple(requirements)
    return parsed


def build_round_rubric(
    base: Mapping[str, Any],
    images: Mapping[str, Sequence[SetImage]],
    requirements: Mapping[str, Mapping[str, Sequence[str]]],
) -> tuple[dict[str, Any], list[str]]:
    """The A0-shaped rubric of the round and the ids of the jobs without a delivered image.

    ``base`` is the frozen A0 rubric: its judge protocol, answer values and decision rules are
    copied unchanged so the judge asks the same questions. A job without a delivered image is not
    in the rubric (there is nothing to judge or label) and is returned by id; the caller reports it
    beside the agreement figures, never inside them."""

    for name in ("judge_protocol", "answer_values", "decision_rules"):
        if name not in base:
            raise RoundAgreementError("base_rubric_incomplete")
    rubric_images: list[dict[str, str]] = []
    cases: dict[str, dict[str, Any]] = {}
    without_image: list[str] = []
    for set_key, jobs in images.items():
        for job in jobs:
            identifier = image_id(set_key, job.case_id)
            if job.image_path is None:
                without_image.append(identifier)
                continue
            rubric_images.append(
                {"image_id": identifier, "path": job.image_path, "case": identifier}
            )
            cases[identifier] = {
                "prompt": job.prompt,
                "requirements": list(requirements[set_key][job.case_id]),
            }
    if not rubric_images:
        raise RoundAgreementError("no_job_has_a_delivered_image")
    rubric = {name: base[name] for name in ("judge_protocol", "answer_values", "decision_rules")}
    rubric.update({"schema": RUBRIC_SCHEMA, "images": rubric_images, "cases": cases})
    return rubric, without_image


def _walk(value: object, depth: int = 0) -> Iterator[Mapping[str, Any]]:
    if depth > MAX_RECORD_DEPTH:
        raise RoundAgreementError("record_too_deep")
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from _walk(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child, depth + 1)


def verifier_relations(documents: Sequence[object]) -> set[tuple[str, str]]:
    """Every ``(relation, independence_scope)`` pair that a verifier record states in the documents.

    A verifier record is a mapping that has both keys as strings (the shape written by the
    automatic review's verifier record); other mappings are ignored."""

    found: set[tuple[str, str]] = set()
    for document in documents:
        for mapping in _walk(document):
            relation, scope = mapping.get("relation"), mapping.get("independence_scope")
            if isinstance(relation, str) and isinstance(scope, str):
                found.add((relation, scope))
    return found


def check_relation(
    documents_by_job: Mapping[str, Sequence[object]], expected_relation: str
) -> tuple[str, str]:
    """The single relation and scope of all judged jobs, or a refusal.

    Every judged job must state a verifier record; all records must agree on both values; and the
    relation must be the one the operator expects (``same_model`` in the round, decision 483). A
    mixed, missing or unexpected relation is refused so the label of the report is never guessed."""

    if not expected_relation.strip():
        raise RoundAgreementError("expected_relation_blank")
    pairs: set[tuple[str, str]] = set()
    for documents in documents_by_job.values():
        job_pairs = verifier_relations(documents)
        if not job_pairs:
            raise RoundAgreementError("relation_missing")
        pairs |= job_pairs
    if not pairs:
        raise RoundAgreementError("relation_missing")
    if len(pairs) != 1:
        raise RoundAgreementError("relation_mixed")
    relation, scope = next(iter(pairs))
    if relation != expected_relation:
        raise RoundAgreementError("relation_unexpected")
    return relation, scope


def require_complete_labels(report: Mapping[str, Any]) -> None:
    """Refuse a comparison whose user or judge answer is missing for any item."""

    if report["missing_or_unlabelled"]:
        raise RoundAgreementError("labels_incomplete")


def option_b_required(report: Mapping[str, Any]) -> bool:
    """True unless both deciding statistics meet the target (decision 483's rule).

    ``below`` and ``undetermined`` (too few decided pairs) both send the round to option B, and so
    does a statistic with no decided pair at all."""

    return any(report[name].get("verdict") != "meets" for name in _DECIDING)


OPTION_B_NOTICE: Final = (
    "Agreement is not shown at the target: the next step is a verifier from a different model "
    "(option B of docs/note/R3-vast-round-plan.md section 7). It is not built and not scheduled; "
    "the user decides after these numbers."
)


def round_report(
    comparison: Mapping[str, Any],
    *,
    relation: str,
    independence_scope: str,
    without_image: Sequence[str],
    sets: Mapping[str, Mapping[str, str]],
) -> dict[str, Any]:
    """The round's agreement report: the A0 statistics plus the relation label, the jobs without
    an image and the option-B notice."""

    needed = option_b_required(comparison)
    return {
        "relation": relation,
        "independence_scope": independence_scope,
        "sets": {key: dict(value) for key, value in sets.items()},
        "jobs_without_delivered_image": list(without_image),
        **comparison,
        "option_b_required": needed,
        "option_b_notice": OPTION_B_NOTICE if needed else None,
    }
