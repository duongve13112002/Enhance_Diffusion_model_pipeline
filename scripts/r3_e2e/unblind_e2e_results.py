"""R3-E2E Un-Blinding and Quality Acceptance Join Script.

Joins blinded rater exports with blinding key manifests, verifies benchmark integrity,
un-blinds candidate assignments into Generation and Correction planes, computes
all protocol metrics with exact Clopper-Pearson confidence lower bounds, and
generates unblinded datasets and markdown audit reports.

Primary sources:
  - .tmp/pm-input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1-4)
  - .tmp/pm-input/E2E_LABEL_PAGE_SPEC.md (sections 4, 5, 7)
  - .tmp/pm-input/E2E_PROMPTS.json
  - tasks/DECISIONS_INDEX.md (185, 186)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import re
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from image_correction.judging_evidence import displayed_file_sha256
from image_correction.vlm_arm import (
    ARM_HAIKU_BANNER,
    ARM_HAIKU_PRIMARY,
    ARM_UNLABELLED,
    RunArmError,
    arm_of,
    arm_roles_of,
    bound_identity,
    run_arm_identity,
)

if TYPE_CHECKING or __package__:
    from .display_binding import blind_display_digest
    from .tool_config import reserved_component
else:
    from display_binding import blind_display_digest
    from tool_config import reserved_component


class ValidationError(Exception):
    """Base validation error for evaluation and unblinding failures."""

    pass


class IncompleteEvaluationError(ValidationError):
    """Raised for missing registered cases or requirements."""

    pass


class InvalidEnumError(ValidationError):
    """Raised when an unrecognized enum literal is provided in ratings."""

    pass


class PathContainmentError(ValueError):
    """Raised when a path is outside the configured root directory."""

    pass


# Protocol allowed enum value sets (QUALITY_ACCEPTANCE_PROTOCOL.md Section 1)
ALLOWED_REQUIREMENT_FIDELITY = frozenset({"satisfied", "partly", "violated"})
ALLOWED_ARTEFACT_SEVERITY = frozenset({"none", "minor", "severe"})
ALLOWED_EXTERIOR_PRESERVATION = frozenset(
    {"preserved", "mild_drift", "corrupted", "not_applicable"}
)
ALLOWED_USABILITY = frozenset({"usable", "unusable"})
# Protocol bound: a numeric seed must survive the browser's JSON export exactly.
MAX_SAFE_SEED = (1 << 53) - 1


def validate_path_containment(path: Path | str, root_dir: Path | str) -> Path:
    """Validate that `path` is contained within `root_dir`.

    Args:
        path: File or directory path to validate.
        root_dir: Configured root boundary directory.

    Returns:
        Absolute resolved Path.

    Raises:
        PathContainmentError: If `path` is not inside `root_dir`.
    """
    if not str(path).strip() or not str(root_dir).strip():
        raise PathContainmentError("Paths must not be blank.")
    for candidate in (Path(root_dir).absolute(), Path(path).absolute()):
        for component in (*reversed(candidate.parents), candidate):
            if reserved_component(component.name):
                raise PathContainmentError("Reserved device path.")
            try:
                info = component.lstat()
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & getattr(
                stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0
            ):
                raise PathContainmentError(f"Links/reparse points are refused: {component}")
    resolved_root = Path(root_dir).resolve()
    if not resolved_root.is_dir():
        raise PathContainmentError("Root must be an existing directory.")
    resolved_path = Path(path).resolve()
    try:
        resolved_path.relative_to(resolved_root)
    except ValueError as err:
        raise PathContainmentError(
            f"Security error: Path '{resolved_path}' escapes root '{resolved_root}'"
        ) from err
    return resolved_path


def _betacf(a: float, b: float, x: float, max_iter: int = 200, eps: float = 1e-15) -> float:
    """Continued fraction for the incomplete beta function using modified Lentz's method."""
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < 1e-30:
        d = 1e-30
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        # Even step
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        h *= d * c

        # Odd step
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < 1e-30:
            d = 1e-30
        c = 1.0 + aa / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        del_h = d * c
        h *= del_h
        if abs(del_h - 1.0) < eps:
            break
    return h


def regularized_incomplete_beta(a: float, b: float, x: float) -> float:
    """Compute regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0

    ln_beta = math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    if x < (a + 1.0) / (a + b + 2.0):
        ln_factor = a * math.log(x) + b * math.log(1.0 - x) - ln_beta
        factor = math.exp(ln_factor) / a
        return factor * _betacf(a, b, x)
    else:
        ln_factor = b * math.log(1.0 - x) + a * math.log(x) - ln_beta
        factor = math.exp(ln_factor) / b
        return 1.0 - factor * _betacf(b, a, 1.0 - x)


def clopper_pearson_lower_bound(k: float, n: int, alpha: float) -> float:
    """Calculate the exact Clopper-Pearson 1-sided (1 - alpha) confidence lower bound.

    Formula:
        p_lower = Beta^{-1}(alpha; k, n - k + 1)
    Special case for k == n (zero failures):
        p_lower = alpha ** (1 / n)  (Protocol section 3 line 47)
    Special case for k == 0:
        p_lower = 0.0

    Args:
        k: Number of successes / weight of positive outcomes.
        n: Total sample size.
        alpha: Explicit significance level, strictly between zero and one.

    Returns:
        Exact lower bound in range [0.0, 1.0].

    Raises:
        ValueError: If n <= 0 or k is not in range [0, n].
    """
    if not math.isfinite(alpha) or not 0 < alpha < 1:
        raise ValueError("alpha must be finite and between zero and one")
    if n <= 0:
        raise ValueError(f"Sample size n must be positive, got {n}")
    if k < 0.0 or k > n:
        raise ValueError(f"Successes k must be in range [0, n] (where n={n}), got {k}")
    if k == 0.0:
        return 0.0
    if k == n:
        return math.pow(alpha, 1.0 / n)

    a = float(k)
    b = float(n - k + 1)

    low = 0.0
    high = 1.0
    for _ in range(65):
        mid = (low + high) / 2.0
        val = regularized_incomplete_beta(a, b, mid)
        if val < alpha:
            low = mid
        else:
            high = mid
    return (low + high) / 2.0


def parse_ratings_file(ratings_path: Path) -> dict[str, Any]:
    """Parse rater export from JSON or CSV format into canonical representation.

    Args:
        ratings_path: Path to the rater export file.

    Returns:
        Dictionary conforming to JSON export schema.

    Raises:
        ValidationError: If format is corrupted or cannot be parsed.
    """
    text = ratings_path.read_text(encoding="utf-8").strip()

    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if not isinstance(parsed, dict):
                raise ValidationError("Export must be an object.")
            return parsed
        except json.JSONDecodeError as err:
            raise ValidationError(f"Invalid JSON export format: {err}") from err

    # Parse CSV format
    try:
        rows = list(csv.reader(io.StringIO(text), strict=True))
    except csv.Error as err:
        raise ValidationError(f"Invalid CSV export: {err}") from err
    if not rows:
        raise ValidationError("Empty ratings export CSV.")

    header = [h.strip() for h in rows[0]]
    expected_header = [
        "case_id",
        "page_version",
        "seed",
        "timestamp",
        "req_idx",
        "a_req_fidelity",
        "b_req_fidelity",
        "a_artefact",
        "b_artefact",
        "exterior_preservation",
        "a_usable",
        "b_usable",
        "notes",
    ]
    bound_header = [*expected_header, "display_digest"]
    if header not in (expected_header, bound_header):
        raise ValidationError(f"Invalid CSV header. Expected {expected_header}, got {header}")

    if len(rows) < 2:
        raise ValidationError("CSV export contains no rating records.")

    if any(len(row) != len(header) for row in rows[1:]):
        raise ValidationError("CSV rows must match the header column count.")
    display_digest = rows[1][-1] if header == bound_header else None
    page_version = rows[1][1]
    seed_str = rows[1][2]
    timestamp = rows[1][3]
    try:
        seed = int(seed_str)
    except ValueError as err:
        raise ValidationError(f"Invalid seed in CSV header: '{seed_str}'") from err

    # Group CSV rows by case_id
    cases_dict: dict[str, dict[str, Any]] = {}
    for r in rows[1:]:
        if r[1:4] != rows[1][1:4] or (header == bound_header and r[-1] != display_digest):
            raise ValidationError("CSV metadata differs between rows.")
        cid = r[0]
        try:
            req_idx = int(r[4])
        except ValueError as err:
            raise ValidationError("Invalid CSV requirement index.") from err
        if req_idx < 0:
            raise ValidationError("CSV requirement index must be nonnegative.")

        a_fid = r[5]
        b_fid = r[6]
        a_art = r[7]
        b_art = r[8]
        pres = r[9]
        a_use = r[10]
        b_use = r[11]
        notes = r[12]

        if cid not in cases_dict:
            cases_dict[cid] = {
                "case_id": cid,
                "ratings_a": {"requirements_map": {}, "artefact": a_art, "usable": a_use},
                "ratings_b": {"requirements_map": {}, "artefact": b_art, "usable": b_use},
                "exterior_preservation": pres,
                "notes": notes,
            }

        previous = cases_dict[cid]
        if req_idx in previous["ratings_a"]["requirements_map"]:
            raise ValidationError(f"Duplicate CSV case/requirement: {cid}/{req_idx}")
        if (a_art, b_art, pres, a_use, b_use, notes) != (
            previous["ratings_a"]["artefact"],
            previous["ratings_b"]["artefact"],
            previous["exterior_preservation"],
            previous["ratings_a"]["usable"],
            previous["ratings_b"]["usable"],
            previous["notes"],
        ):
            raise ValidationError(f"Conflicting CSV case ratings: {cid}")
        cases_dict[cid]["ratings_a"]["requirements_map"][req_idx] = a_fid
        cases_dict[cid]["ratings_b"]["requirements_map"][req_idx] = b_fid

    responses: list[dict[str, Any]] = []
    for cdata in cases_dict.values():
        reqs_a_map = cdata["ratings_a"].pop("requirements_map")
        reqs_b_map = cdata["ratings_b"].pop("requirements_map")

        indices = sorted(reqs_a_map)
        if indices != list(range(len(indices))):
            raise ValidationError("CSV requirement indices must be contiguous from zero.")
        reqs_a = [reqs_a_map[i] for i in indices]
        reqs_b = [reqs_b_map[i] for i in indices]

        cdata["ratings_a"]["requirements"] = reqs_a
        cdata["ratings_b"]["requirements"] = reqs_b
        responses.append(cdata)

    return {
        "page_version": page_version,
        "display_digest": display_digest,
        "seed": seed,
        "timestamp": timestamp,
        "rater_id": None,  # Protocol CSV has no rater-id column; do not invent identity.
        "responses": responses,
    }


def unique_rows(rows: Any, id_field: str) -> dict[str, dict[str, Any]]:
    """Reject malformed and duplicate rows before building any join map."""
    if not isinstance(rows, list):
        raise ValidationError("Expected an array of row objects.")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValidationError("Every row must be an object.")
        cid = row.get(id_field)
        if not isinstance(cid, str) or not cid.strip():
            raise ValidationError(f"Missing or invalid {id_field}.")
        if cid in result:
            raise ValidationError(f"Duplicate case id: {cid}")
        result[cid] = row
    return result


def validate_ratings(ratings: Any, count: int, cid: str, candidate: str) -> None:
    """Validate every rating field, including container types, before joining."""
    if not isinstance(ratings, dict):
        raise ValidationError(f"Case '{cid}' {candidate} ratings must be an object.")
    reqs = ratings.get("requirements")
    if not isinstance(reqs, list):
        raise ValidationError(f"Case '{cid}' {candidate} requirements must be an array.")
    if len(reqs) != count:
        raise IncompleteEvaluationError(
            f"Case '{cid}' {candidate} requirement count mismatch: "
            f"expected {count}, got {len(reqs)}."
        )
    for value in reqs:
        if not value:
            raise IncompleteEvaluationError(f"Case '{cid}' requirement unanswered.")
        if not isinstance(value, str) or value not in ALLOWED_REQUIREMENT_FIDELITY:
            raise InvalidEnumError(f"Invalid requirement fidelity '{value}' in case '{cid}'.")
    for field, allowed in (("artefact", ALLOWED_ARTEFACT_SEVERITY), ("usable", ALLOWED_USABILITY)):
        value = ratings.get(field)
        if not value:
            raise IncompleteEvaluationError(f"Case '{cid}' {candidate} {field} missing.")
        if not isinstance(value, str) or value not in allowed:
            raise InvalidEnumError(f"Invalid {field} '{value}' in case '{cid}'.")


def validate_scope(prompt: dict[str, Any], preservation: Any, cid: str) -> None:
    """Scope comes exclusively from the registered prompts, never the export."""
    scope = prompt.get("preferred_edit_scope")
    if scope not in ("local", "global"):
        raise ValidationError(f"Case '{cid}' has missing/invalid registered edit scope.")
    if not isinstance(preservation, str) or preservation not in ALLOWED_EXTERIOR_PRESERVATION:
        raise InvalidEnumError(f"Invalid exterior preservation '{preservation}' in case '{cid}'.")
    if (scope == "global") != (preservation == "not_applicable"):
        raise ValidationError(
            f"Case '{cid}': preservation conflicts with registered {scope} scope."
        )


def validate_noop(evidence: Any, cid: str) -> None:
    """Require generator-owned decoded-pixel evidence, rejecting legacy guesses."""
    if not isinstance(evidence, dict) or type(evidence.get("is_noop")) is not bool:
        raise ValidationError(f"Case '{cid}': missing/invalid no-op pixel evidence.")
    hashes = [
        evidence.get(field) for field in ("generation_pixel_sha256", "correction_pixel_sha256")
    ]
    if any(
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value) for value in hashes
    ):
        raise ValidationError(f"Case '{cid}': invalid pixel hashes.")
    if evidence["is_noop"] != (hashes[0] == hashes[1]):
        raise ValidationError(f"Case '{cid}': inconsistent no-op pixel evidence.")


def verify_evaluation_integrity(
    rater_data: dict[str, Any],
    blinding_key: dict[str, Any],
    prompts_data: list[dict[str, Any]],
) -> None:
    """Validate the complete export and key before any A/B join or metric calculation."""
    if not isinstance(rater_data, dict) or not isinstance(blinding_key, dict):
        raise ValidationError("Export and key must be objects.")
    key_seed = blinding_key.get("seed")
    if type(key_seed) is not int or type(rater_data.get("seed")) is not int:
        raise ValidationError("Seed must be an integer in key and export.")
    if abs(key_seed) > MAX_SAFE_SEED or abs(rater_data["seed"]) > MAX_SAFE_SEED:
        raise ValidationError("Seed exceeds the JavaScript-safe integer range.")
    if rater_data["seed"] != key_seed:
        raise ValidationError("Seed mismatch between export and key.")
    version = blinding_key.get("page_version")
    if not isinstance(version, str) or not version.strip():
        raise ValidationError("Key page version is missing or invalid.")
    if rater_data.get("page_version") != version:
        raise ValidationError(f"Page version mismatch: expected '{version}'.")
    responses = unique_rows(rater_data.get("responses"), "case_id")
    prompts = unique_rows(prompts_data, "id")
    if not prompts:
        raise ValidationError("Prompt registry must not be empty.")
    extras = responses.keys() - prompts.keys()
    if extras:
        raise ValidationError(f"Unknown evaluation cases: {sorted(extras)}")
    if responses.keys() != prompts.keys():
        raise IncompleteEvaluationError(
            f"Incomplete evaluation: Expected {len(prompts)} answered cases, "
            f"but found {len(responses)} in export."
        )
    for field in ("ab_assignment", "no_op"):
        mapping = blinding_key.get(field)
        if not isinstance(mapping, dict) or mapping.keys() != prompts.keys():
            raise ValidationError(f"Key {field} must match registered prompt ids exactly.")
    order = blinding_key.get("case_order")
    if (
        not isinstance(order, list)
        or any(not isinstance(cid, str) for cid in order)
        or (len(order) != len(prompts) or set(order) != prompts.keys())
    ):
        raise ValidationError("Key case_order must contain each registered prompt once.")
    for cid, prompt in prompts.items():
        reqs = prompt.get("checkable_requirements")
        if (
            not isinstance(reqs, list)
            or not reqs
            or any(not isinstance(req, str) or not req.strip() for req in reqs)
        ):
            raise ValidationError(f"Case '{cid}' registered requirements are invalid.")
        row = responses[cid]
        validate_ratings(row.get("ratings_a"), len(reqs), cid, "Candidate A")
        validate_ratings(row.get("ratings_b"), len(reqs), cid, "Candidate B")
        validate_scope(prompt, row.get("exterior_preservation"), cid)
        assignment = blinding_key["ab_assignment"][cid]
        if assignment not in (
            {"A": "generation", "B": "correction"},
            {"A": "correction", "B": "generation"},
        ):
            raise ValidationError(f"Invalid assignment for case '{cid}'.")
        validate_noop(blinding_key["no_op"][cid], cid)


def unblind_responses(
    rater_responses: list[dict[str, Any]],
    blinding_key: dict[str, Any],
) -> list[dict[str, Any]]:
    """Un-blind A/B responses into Generation (G) and Correction (C) planes.

    Args:
        rater_responses: List of raw rater response objects.
        blinding_key: Blinding key manifest containing ab_assignment.

    Returns:
        List of unblinded response objects.

    Raises:
        ValidationError: If assignment is missing or corrupted.
    """
    ab_map = blinding_key.get("ab_assignment", {})
    hidden_identities = blinding_key.get("hidden_arm_identity", {})
    if not isinstance(hidden_identities, dict) or any(
        not isinstance(identity, dict) for identity in hidden_identities.values()
    ):
        raise ValidationError("Key hidden_arm_identity must map cases to objects.")

    unblinded_list: list[dict[str, Any]] = []
    unique_rows(rater_responses, "case_id")
    for resp in rater_responses:
        cid = resp["case_id"]
        assignment = ab_map.get(cid)
        if not assignment:
            raise ValidationError(f"Missing blinding assignment for case '{cid}'.")

        if assignment not in (
            {"A": "generation", "B": "correction"},
            {"A": "correction", "B": "generation"},
        ):
            raise ValidationError(f"Invalid assignment for case '{cid}'.")
        a_role = assignment["A"]
        evidence = blinding_key.get("no_op", {}).get(cid)
        validate_noop(evidence, cid)

        if a_role == "generation":
            ratings_gen = resp["ratings_a"]
            ratings_corr = resp["ratings_b"]
        else:
            ratings_gen = resp["ratings_b"]
            ratings_corr = resp["ratings_a"]

        unblinded_list.append(
            {
                "case_id": cid,
                "ratings_gen": ratings_gen,
                "ratings_corr": ratings_corr,
                "exterior_preservation": resp["exterior_preservation"],
                "notes": resp.get("notes", ""),
                "hidden_arm_identity": hidden_identities.get(cid, {}),
                "no_op": evidence,
            }
        )

    return unblinded_list


def validate_metric_targets(value: Any) -> dict[str, float]:
    """Require every observed-rate policy; metric identifiers are schema, rates are input."""
    keys = {
        "m_req_sat",
        "r_usable_gen",
        "r_repair",
        "r_preserve",
        "r_usable_e2e",
        "r_noop",
        "partial_credit",
    }
    if not isinstance(value, dict) or value.keys() != keys:
        raise ValidationError("metric_targets_missing_or_unknown")
    if any(
        type(rate) not in {int, float} or not 0 <= rate <= 1 or not math.isfinite(rate)
        for rate in value.values()
    ):
        raise ValidationError("metric_target_invalid")
    return {key: float(rate) for key, rate in value.items()}


def compute_protocol_metrics(
    unblinded_cases: list[dict[str, Any]],
    prompts_data: list[dict[str, Any]],
    *,
    confidence_alpha: float,
    metric_targets: dict[str, float],
    legacy: bool = False,
) -> dict[str, dict[str, Any]]:
    """Apply protocol populations; empty samples are never evidence of acceptance.

    N_edited excludes decoded-pixel no-ops. Preservation additionally excludes
    registered global scope, where exterior judgement is not applicable.
    Fractional requirement scores use the protocol's continuous beta extension.
    """
    metric_targets = validate_metric_targets(metric_targets)
    cases = unique_rows(unblinded_cases, "case_id")
    prompts = unique_rows(prompts_data, "id")
    if cases.keys() != prompts.keys():
        raise IncompleteEvaluationError("Evaluation cases must match registered prompts exactly.")
    # Validate all records before any zip, aggregation or denominator selection.
    for cid, prompt in prompts.items():
        reqs = prompt.get("checkable_requirements")
        if not isinstance(reqs, list):
            raise ValidationError(f"Case '{cid}': invalid registered requirements.")
        c = cases[cid]
        validate_ratings(c.get("ratings_gen"), len(reqs), cid, "generation")
        validate_ratings(c.get("ratings_corr"), len(reqs), cid, "correction")
        validate_scope(prompt, c.get("exterior_preservation"), cid)
        validate_noop(c.get("no_op"), cid)
    total_cases = len(cases)
    total_req_count = 0
    satisfied_score = 0.0
    defect_count = repaired_count = 0
    for c in cases.values():
        gen_reqs = c["ratings_gen"]["requirements"]
        corr_reqs = c["ratings_corr"]["requirements"]
        total_req_count += len(gen_reqs)
        for g_r, c_r in zip(gen_reqs, corr_reqs, strict=True):
            if g_r == "satisfied":
                satisfied_score += 1.0
            elif g_r == "partly":
                satisfied_score += metric_targets["partial_credit"]
            if g_r != "satisfied":
                defect_count += 1
                if c_r == "satisfied":
                    repaired_count += 1
    edited = [c for c in cases.values() if not c["no_op"]["is_noop"]]
    local_edited = [c for c in edited if prompts[c["case_id"]]["preferred_edit_scope"] == "local"]
    clean = [
        c
        for c in cases.values()
        if c["ratings_gen"]["artefact"] == "none"
        and all(r == "satisfied" for r in c["ratings_gen"]["requirements"])
    ]
    usable_gen = sum(c["ratings_gen"]["usable"] == "usable" for c in cases.values())
    usable_final = sum(c["ratings_corr"]["usable"] == "usable" for c in cases.values())

    def metric(name: str, k: float, n: int, target: float | None) -> dict[str, Any]:
        rate = k / n if n else None
        passed = rate >= target if rate is not None and target is not None else None
        return {
            "name": name,
            "k": k,
            "n": n,
            "observed_rate": rate,
            "confidence_level": 1 - confidence_alpha,
            "cp_lower_bound": clopper_pearson_lower_bound(k, n, alpha=confidence_alpha)
            if n
            else None,
            "target": target,
            "passed": None if legacy else passed,
            "status": "legacy"
            if legacy
            else "not_evaluable"
            if not n
            else ("info" if target is None else ("pass" if passed else "shortfall")),
        }

    # The run supplies and records its pre-registered policy; source never pins thresholds.
    metrics = {
        "m_req_sat": metric(
            "Generation Requirement Satisfaction",
            satisfied_score,
            total_req_count,
            metric_targets["m_req_sat"],
        ),
        "r_usable_gen": metric(
            "Usable Generation Rate", usable_gen, total_cases, metric_targets["r_usable_gen"]
        ),
        "r_clean_gen": metric(
            "Clean Artefact Rate",
            sum(c["ratings_gen"]["artefact"] == "none" for c in cases.values()),
            total_cases,
            None,
        ),
        "r_repair": metric(
            "Defect Repair Rate", repaired_count, defect_count, metric_targets["r_repair"]
        ),
        "r_preserve": metric(
            "Exterior Preservation Rate",
            sum(c["exterior_preservation"] == "preserved" for c in local_edited),
            len(local_edited),
            metric_targets["r_preserve"],
        ),
        "r_usable_corr": metric(
            "Usable Correction Rate",
            sum(c["ratings_corr"]["usable"] == "usable" for c in edited),
            len(edited),
            None,
        ),
        "r_usable_e2e": metric(
            "End-to-End Usable Rate", usable_final, total_cases, metric_targets["r_usable_e2e"]
        ),
        "r_noop": metric(
            "Validated No-Op Accuracy",
            sum(c["no_op"]["is_noop"] for c in clean),
            len(clean),
            metric_targets["r_noop"],
        ),
        "delta_y": {
            "name": "Net Usability Yield",
            "k": None,
            "n": total_cases,
            "observed_rate": (usable_final - usable_gen) / total_cases if total_cases else None,
            "confidence_level": 1 - confidence_alpha,
            "cp_lower_bound": None,
            "target": None,
            "passed": None,
            "status": "info" if total_cases else "not_evaluable",
        },
    }
    return metrics


def verify_blind_display(root: Path, key: dict[str, Any], ratings: dict[str, Any]) -> bool:
    """Return whether the ratings are legacy, or verify their v2 display receipt."""
    digest = ratings.get("display_digest")
    if "display_evidence" not in key and digest is None:
        return True
    receipt = key.get("display_evidence")
    if (
        not isinstance(receipt, dict)
        or not isinstance(digest, str)
        or digest != receipt.get("digest")
    ):
        raise ValidationError("Blind display digest is missing or mismatched.")
    try:
        output = validate_path_containment(root / receipt["directory"], root)
        actual = blind_display_digest(root, output, key, receipt["cases"])
        page_sha256 = displayed_file_sha256(root, output / "index.html")
    except (OSError, ValueError, TypeError, KeyError):
        raise ValidationError("Blind display evidence is unreadable.") from None
    if actual != digest or page_sha256 != receipt.get("page_sha256"):
        raise ValidationError("Blind display evidence changed.")
    return False


def verify_arm_bindings(hidden_identities: Any, root: Path) -> None:
    """Re-read every case's run record and refuse a key that disagrees with it (decision 412).

    The key states each case's arm, role table and ``run_directory``; the run directory's
    ``vlm-arm.json`` and ``run-summary.json`` are the authority. A key that omits the label of a
    run that recorded one, that contradicts it, or that labels a case with no run behind it is
    refused, so a labelled run is never reported as the single legacy result.
    """

    if not isinstance(hidden_identities, dict):
        return
    for cid, identity in hidden_identities.items():
        if not isinstance(identity, dict):
            continue
        try:
            label = arm_of(identity)
        except ValueError:
            raise ValidationError(
                f"Case '{cid}': hidden_arm_identity.vlm_arm is not a known arm."
            ) from None
        declared = identity.get("run_directory")
        if declared is None and label != ARM_UNLABELLED:
            raise ValidationError(f"Case '{cid}': a labelled case needs its run_directory.")
        if declared is not None and (not isinstance(declared, str) or not declared.strip()):
            raise ValidationError(f"Case '{cid}': run_directory must be text.")
        try:
            run_arm = (
                None
                if declared is None
                else run_arm_identity(validate_path_containment(root / declared, root), cid)
            )
            bound_identity(identity, run_arm, require_claim=True)
        except RunArmError as error:
            raise ValidationError(f"Case '{cid}': {error}.") from None
        except PathContainmentError:
            raise ValidationError(f"Case '{cid}': run_directory is refused.") from None


def partition_cases_by_arm(
    unblinded_cases: list[dict[str, Any]],
) -> dict[str, list[dict[str, Any]]]:
    """Split the unblinded cases by the VLM arm their private key names (decision 412).

    A case without a label is ``unlabelled_legacy``, never inferred as any arm; an unknown label
    is refused. The partitions are evaluated one by one and never pooled.
    """

    partitions: dict[str, list[dict[str, Any]]] = {}
    for case in unblinded_cases:
        try:
            arm = arm_of(case.get("hidden_arm_identity", {}))
        except ValueError:
            raise ValidationError(
                f"Case '{case.get('case_id')}': hidden_arm_identity.vlm_arm is not a known arm."
            ) from None
        partitions.setdefault(arm, []).append(case)
    return dict(sorted(partitions.items()))


def arm_role_table(arm_cases: list[dict[str, Any]]) -> list[dict[str, str | None]] | None:
    """The role-to-provider table of one arm, identical across its cases, else ``None``.

    The report prints it so a Haiku result is never read as an all-cloud pipeline: only the
    merged VLM role moves, and the table names who answered each role.
    """

    tables = set()
    for case in arm_cases:
        try:
            tables.add(arm_roles_of(case.get("hidden_arm_identity", {})))
        except ValueError:
            raise ValidationError(
                f"Case '{case.get('case_id')}': hidden_arm_identity.vlm_roles is not a role table."
            ) from None
    if len(tables) > 1:
        raise ValidationError("The cases of one VLM arm record different role tables.")
    table = next(iter(tables), None)
    if table is None:
        return None
    return [{"role": role, "provider": provider, "model": model} for role, provider, model in table]


def _role_table_lines(roles: list[dict[str, str | None]] | None, *, required: bool) -> list[str]:
    if roles is None:
        if not required:
            return []
        return ["- **Role-to-provider table**: not recorded in the case identities."]
    lines = ["", "| VLM role | Provider | Model |", "|---|---|---|"]
    lines.extend(
        f"| {row['role']} | {row['provider']} | {row['model'] or 'n/a'} |" for row in roles
    )
    return lines


def generate_arm_report(
    arms: dict[str, dict[str, Any]],
    rater_id: str,
    seed: int,
    page_version: str,
    timestamp: str,
) -> str:
    """One section per VLM arm, each with its own metrics; there is no pooled result.

    The Haiku arm carries its fixed banner and an exploratory notice: its sample is the
    pre-registered window of at most the granted calls, so its gate statuses are information
    and assert no qualification.
    """

    lines = [
        "# R3-E2E Quality Acceptance Audit Report by VLM arm",
        "",
        "Each arm below is evaluated on its own cases; no pooled rate is computed.",
        "",
    ]
    for arm, data in arms.items():
        preface: list[str] = [f"- **Cases in this arm**: {data['n_cases']}"]
        if arm == ARM_HAIKU_PRIMARY:
            preface = [
                f"**{ARM_HAIKU_BANNER}**",
                "",
                *preface,
                (
                    "- **Exploratory sample**: the cases of a pre-registered window of at most "
                    "the granted calls; every gate status below is information only and no "
                    "R-261 qualification is asserted. Failed arm jobs stay in the run "
                    "summary's `cases_total`."
                ),
            ]
        elif arm == ARM_UNLABELLED:
            preface.append("- **Unlabelled legacy evidence**: it carries no VLM arm label.")
        preface.extend(_role_table_lines(data.get("roles"), required=arm == ARM_HAIKU_PRIMARY))
        lines.append(
            generate_markdown_report(
                data["metrics"],
                rater_id,
                seed,
                page_version,
                timestamp,
                heading=f"# Arm: {arm}",
                preface=preface,
            )
        )
        lines.append("")
    return "\n".join(lines)


def generate_markdown_report(
    metrics: dict[str, dict[str, Any]],
    rater_id: str,
    seed: int,
    page_version: str,
    timestamp: str,
    heading: str = "# R3-E2E Quality Acceptance Audit Report",
    preface: list[str] | None = None,
) -> str:
    """Format evaluation metrics into an audit-ready Markdown report.

    Per Decision 186: R3 is judged on observed rates over the configured prompt set,
    with one-sided Clopper-Pearson lower bounds at the recorded confidence level.

    Args:
        metrics: Metric dictionary from compute_protocol_metrics.
        rater_id: Identifier of the evaluator.
        seed: Randomization seed.
        page_version: Page schema version.
        timestamp: Evaluation timestamp.

    Returns:
        Formatted markdown string.
    """
    lines = [
        heading,
        "",
        *([*preface, ""] if preface else []),
        f"- **Evaluator**: {rater_id}",
        f"- **Randomization Seed**: {seed}",
        f"- **Page Version**: {page_version}",
        f"- **Evaluation Timestamp**: {timestamp}",
        (
            "- **Standard**: Pre-registered protocol "
            "(QUALITY_ACCEPTANCE_PROTOCOL.md, decision 185/186)"
        ),
        "",
        "## Summary of Evaluated Metrics",
        "",
        (
            "| Metric Plane & Name | Sample Size ($n$) | Successes ($k$) | "
            "Observed Rate | CP Lower Bound | Target Threshold | Gate Status |"
        ),
        "|---|---|---|---|---|---|---|",
    ]

    for key, data in metrics.items():
        name = data["name"]
        n_str = str(data["n"]) if data["n"] is not None else "-"
        k_str = (
            f"{data['k']:.1f}"
            if isinstance(data["k"], float)
            else (str(data["k"]) if data["k"] is not None else "-")
        )
        if data["observed_rate"] is None:
            obs_rate = "n/a (n=0)"
        else:
            obs_rate = (
                f"{data['observed_rate'] * 100:.1f}%"
                if key != "delta_y"
                else f"{data['observed_rate'] * 100:+.1f}%"
            )

        if data["cp_lower_bound"] is not None:
            cp_str = (
                f"{data['cp_lower_bound'] * 100:.1f}% ({data['confidence_level']:.1%} confidence)"
            )
        else:
            cp_str = "-"

        if data["target"] is not None:
            tgt_str = f"≥ {data['target'] * 100:.1f}%"
            status_str = "PASS" if data["passed"] else "**SHORTFALL**"
        else:
            tgt_str = "-"
            status_str = "INFO"

        if data["status"] == "not_evaluable":
            status_str = "not_evaluable"
            cp_str = "n/a (n=0)"
        lines.append(
            f"| {name} | {n_str} | {k_str} | {obs_rate} | {cp_str} | {tgt_str} | {status_str} |"
        )

    lines.extend(
        [
            "",
            "## Gate Decision & Attribution Policy",
            "",
            "Per pre-registered Protocol section 4 (decision 185, N045):",
            "- Every targeted metric must be evaluable and meet its observed target to pass.",
            "- n=0 is not_evaluable and cannot count as PASS.",
            "- Fractional k uses a continuous beta extension, not an exact binomial bound.",
            "- N_edited excludes pixel no-ops; preservation also excludes global scope.",
            (
                "- Any shortfall requires a written diagnostic proof note attributing "
                "failure to model, hardware, or pipeline, never a relaxed gate."
            ),
            "",
        ]
    )

    return "\n".join(lines)


def unblind_and_evaluate(
    ratings_path: Path | str,
    blinding_key_path: Path | str,
    prompts_path: Path | str,
    output_json_path: Path | str | None = None,
    output_report_path: Path | str | None = None,
    root_dir: Path | str | None = None,
    evaluation_config: Any = None,
    include_add_review: bool = False,
    *,
    confidence_alpha: float,
    metric_targets: dict[str, float],
) -> tuple[dict[str, Any], str]:
    """Execute complete un-blinding join and protocol evaluation pipeline.

    Args:
        ratings_path: Path to rater export (JSON or CSV).
        blinding_key_path: Path to blinding_key.json.
        prompts_path: Path to E2E_PROMPTS.json.
        output_json_path: Optional path to save unblinded JSON dataset.
        output_report_path: Optional path to save markdown audit report.
        root_dir: Configured root boundary directory.

    Returns:
        Tuple of (unblinded_dataset_dict, markdown_report_str).
    """
    metric_targets = validate_metric_targets(metric_targets)
    effective_root = validate_path_containment(
        Path.cwd() if root_dir is None else root_dir, Path.cwd() if root_dir is None else root_dir
    )

    res_ratings = validate_path_containment(ratings_path, effective_root)
    res_key = validate_path_containment(blinding_key_path, effective_root)
    res_prompts = validate_path_containment(prompts_path, effective_root)

    outputs = []
    for output_path in (output_json_path, output_report_path):
        if output_path is not None:
            target = validate_path_containment(output_path, effective_root)
            if target.exists() or target in outputs:
                raise ValidationError(f"Refusing to overwrite output: {target}")
            outputs.append(target)

    if not res_ratings.exists():
        raise FileNotFoundError(f"Ratings export file not found: {res_ratings}")
    if not res_key.exists():
        raise FileNotFoundError(f"Blinding key file not found: {res_key}")
    if not res_prompts.exists():
        raise FileNotFoundError(f"Prompts file not found: {res_prompts}")

    # Load files
    rater_data = parse_ratings_file(res_ratings)
    with open(res_key, encoding="utf-8") as f:
        blinding_key = json.load(f)
    # Public case IDs carry no provenance. Resolve only through the private key.
    blind_ids = blinding_key.get("blind_ids", {})
    if isinstance(blind_ids, dict):
        reverse = {v: k for k, v in blind_ids.items()}
        if len(reverse) != len(blind_ids):
            raise ValidationError("Duplicate display identity.")
        responses = rater_data.get("responses", [])
        if any(row.get("case_id") in reverse for row in responses):
            if any(row.get("case_id") not in reverse for row in responses):
                raise ValidationError("Mixed or unknown display identities.")
            rater_data = {
                **rater_data,
                "responses": [{**row, "case_id": reverse[row["case_id"]]} for row in responses],
            }
    if evaluation_config is not None:
        if TYPE_CHECKING or __package__:
            from .tool_config import configured_prompts
        else:
            from tool_config import configured_prompts
        prompts_data = configured_prompts(
            effective_root, evaluation_config.prompt_set, str(res_prompts)
        )
        if blinding_key.get("prompt_set") != evaluation_config.prompt_set.model_dump():
            raise ValidationError("Key prompt registry binding mismatch.")
    else:
        with open(res_prompts, encoding="utf-8") as f:
            prompts_data = json.load(f)

    # Decision 412: the arm of every case is re-read from its run directory before any report.
    verify_arm_bindings(blinding_key.get("hidden_arm_identity", {}), effective_root)

    # Stages 1, 2, 3 Verifications
    verify_evaluation_integrity(
        rater_data=rater_data,
        blinding_key=blinding_key,
        prompts_data=prompts_data,
    )
    legacy = verify_blind_display(effective_root, blinding_key, rater_data)

    # Stage 4: Un-blinding Join
    unblinded_cases = unblind_responses(
        rater_responses=rater_data["responses"],
        blinding_key=blinding_key,
    )

    # Stage 5: Metric Computations, one VLM arm at a time (decision 412): never pooled.
    partitions = partition_cases_by_arm(unblinded_cases)
    metadata = {
        "confidence_level": 1 - confidence_alpha,
        "page_version": blinding_key["page_version"],
        "seed": blinding_key.get("seed"),
        "timestamp": rater_data.get("timestamp"),
        "rater_id": rater_data.get("rater_id"),
        "label_evidence": "legacy" if legacy else "bound_v2",
        "legacy_excluded": len(unblinded_cases) if legacy else 0,
    }
    unblinded_payload: dict[str, Any]
    if set(partitions) <= {ARM_UNLABELLED}:
        metrics = compute_protocol_metrics(
            unblinded_cases,
            prompts_data,
            confidence_alpha=confidence_alpha,
            metric_targets=metric_targets,
            legacy=legacy,
        )
        report_markdown = generate_markdown_report(
            metrics=metrics,
            rater_id=rater_data.get("rater_id", "user"),
            seed=blinding_key["seed"],
            page_version=blinding_key["page_version"],
            timestamp=rater_data.get("timestamp", ""),
        )
        unblinded_payload = {"metadata": metadata, "metrics": metrics, "cases": unblinded_cases}
    else:
        arm_results: dict[str, dict[str, Any]] = {}
        for arm, arm_cases in partitions.items():
            case_ids = {case["case_id"] for case in arm_cases}
            arm_results[arm] = {
                "n_cases": len(arm_cases),
                "exploratory": arm == ARM_HAIKU_PRIMARY,
                "roles": arm_role_table(arm_cases),
                "metrics": compute_protocol_metrics(
                    arm_cases,
                    [item for item in prompts_data if item.get("id") in case_ids],
                    confidence_alpha=confidence_alpha,
                    metric_targets=metric_targets,
                    legacy=legacy,
                ),
            }
        report_markdown = generate_arm_report(
            arm_results,
            rater_id=rater_data.get("rater_id", "user"),
            seed=blinding_key["seed"],
            page_version=blinding_key["page_version"],
            timestamp=rater_data.get("timestamp", ""),
        )
        # No top-level "metrics": a pooled result across arms does not exist.
        unblinded_payload = {"metadata": metadata, "arms": arm_results, "cases": unblinded_cases}

    if legacy:
        report_markdown = (
            f"**Legacy labels excluded from acceptance: {len(unblinded_cases)}.**\n\n"
            + report_markdown
        )

    if include_add_review:
        if evaluation_config is None:
            raise ValidationError("ADD review requires evaluation configuration.")
        if TYPE_CHECKING or __package__:
            from .add_review import verify_add_reviews
        else:
            from add_review import verify_add_reviews
        audit = verify_add_reviews(
            effective_root,
            evaluation_config.add_review.manifest_file,
            evaluation_config.add_review.export_file,
            binding_dir=effective_root / evaluation_config.add_review.binding_directory,
            confidence_alpha=confidence_alpha,
            false_pass_target_rate=evaluation_config.add_review.false_pass_target_rate,
        )
        unblinded_payload["add_audit"] = audit
        report_markdown += (
            "\n## ADD human audit\n\n"
            f"Judged: {audit['human_judged']}; cannot_judge: {audit['cannot_judge']}; "
            f"completed_unverified: {audit['completed_unverified']}. "
            f"False passes k/n: {audit['false_pass']['k']}/{audit['false_pass']['n']}; "
            f"{audit['false_pass']['confidence_level']:.1%} CP upper bound: "
            f"{audit['false_pass']['cp_upper_bound']}. "
            "Human verdicts never change pipeline status.\n"
        )

    if output_json_path is not None:
        res_out_json = validate_path_containment(output_json_path, effective_root)
        res_out_json.parent.mkdir(parents=True, exist_ok=True)
        with open(res_out_json, "x", encoding="utf-8") as f:
            json.dump(unblinded_payload, f, indent=2, sort_keys=True)

    if output_report_path is not None:
        res_out_rep = validate_path_containment(output_report_path, effective_root)
        res_out_rep.parent.mkdir(parents=True, exist_ok=True)
        with open(res_out_rep, "x", encoding="utf-8") as f:
            f.write(report_markdown)

    return unblinded_payload, report_markdown


def main() -> None:
    """CLI entrypoint for unblind_e2e_results.py."""
    parser = argparse.ArgumentParser(
        description="Un-blind R3-E2E evaluation datasets and compute quality acceptance metrics."
    )
    parser.add_argument(
        "--ratings",
        type=str,
        required=True,
        help="Path to rater export file (JSON or CSV).",
    )
    parser.add_argument(
        "--blinding-key",
        type=str,
        required=True,
        help="Path to blinding_key.json file.",
    )
    parser.add_argument(
        "--prompts",
        type=str,
        required=False,
        help="Optional exact configured prompt path assertion.",
    )
    parser.add_argument(
        "--output-json",
        type=str,
        default=None,
        help="Optional path to output unblinded_labels.json.",
    )
    parser.add_argument(
        "--output-report",
        type=str,
        default=None,
        help="Optional path to output markdown audit report.",
    )
    parser.add_argument(
        "--root-dir",
        type=str,
        required=True,
        help="Configured root boundary directory for path containment check.",
    )

    parser.add_argument("--config", required=True, help="Hash-bound evaluation YAML.")
    parser.add_argument(
        "--metric-targets", required=True, help="Required pre-registered JSON rates."
    )
    parser.add_argument("--include-add-review", action="store_true")
    args = parser.parse_args()

    try:
        if TYPE_CHECKING or __package__:
            from .tool_config import CONFIG_BYTES, load_config, read_bounded, strict_json
        else:
            from tool_config import CONFIG_BYTES, load_config, read_bounded, strict_json
        root = Path(args.root_dir).absolute()
        evaluation = load_config(root, args.config)
        metric_targets = validate_metric_targets(
            strict_json(
                read_bounded(validate_path_containment(args.metric_targets, root), CONFIG_BYTES)
            )
        )
        _, report_md = unblind_and_evaluate(
            ratings_path=args.ratings,
            blinding_key_path=args.blinding_key,
            prompts_path=root / (args.prompts or evaluation.prompt_set.file),
            output_json_path=args.output_json,
            output_report_path=args.output_report,
            root_dir=args.root_dir,
            evaluation_config=evaluation,
            confidence_alpha=evaluation.confidence_alpha,
            metric_targets=metric_targets,
            include_add_review=args.include_add_review,
        )
        print("Un-blinding evaluation completed successfully.")
        if args.output_report:
            print(f"Report written to: {args.output_report}")
        else:
            print("\n" + report_md)
    except (
        ValidationError,
        IncompleteEvaluationError,
        InvalidEnumError,
        PathContainmentError,
        OSError,
        ValueError,
    ) as err:
        print(f"Evaluation Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
