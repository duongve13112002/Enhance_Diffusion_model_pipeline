"""R3-E2E Un-Blinding and Quality Acceptance Join Script.

Joins blinded rater exports with blinding key manifests, verifies benchmark integrity,
un-blinds candidate assignments into Generation and Correction planes, computes
all protocol metrics with exact Clopper-Pearson confidence lower bounds, and
generates unblinded datasets and markdown audit reports.

Primary sources:
  - input/QUALITY_ACCEPTANCE_PROTOCOL.md (sections 1-4)
  - input/E2E_LABEL_PAGE_SPEC.md (sections 4, 5, 7)
  - input/E2E_PROMPTS.json
  - tasks/DECISIONS_INDEX.md (185, 186)
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import math
import sys
from pathlib import Path
from typing import Any


class ValidationError(Exception):
    """Base validation error for evaluation and unblinding failures."""

    pass


class IncompleteEvaluationError(ValidationError):
    """Raised when an evaluation dataset is incomplete (< 50 cases or missing requirements)."""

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


def validate_path_containment(path: Path | str, root_dir: Path | str) -> Path:
    """Validate that `path` is contained within `root_dir`.

    Args:
        path: File or directory path to validate.
        root_dir: Configured root boundary directory.

    Returns:
        Absolute resolved Path.

    Raises:
        PathContainmentError: If `path` escapes `root_dir`.
    """
    resolved_root = Path(root_dir).resolve()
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


def clopper_pearson_lower_bound(k: float, n: int, alpha: float = 0.05) -> float:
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
        alpha: Significance level (default 0.05 for 95% one-sided confidence).

    Returns:
        Exact lower bound in range [0.0, 1.0].

    Raises:
        ValueError: If n <= 0 or k is not in range [0, n].
    """
    if n <= 0:
        raise ValueError(f"Sample size n must be positive, got {n}")
    if k < 0.0 or k > n:
        raise ValueError(f"Successes k must be in range [0, n] (where n={n}), got {k}")
    if k == 0.0:
        return 0.0
    if k == n:
        return alpha ** (1.0 / n)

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
            return json.loads(text)
        except json.JSONDecodeError as err:
            raise ValidationError(f"Invalid JSON export format: {err}") from err

    # Parse CSV format
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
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
    if header != expected_header:
        raise ValidationError(f"Invalid CSV header. Expected {expected_header}, got {header}")

    if len(rows) < 2:
        raise ValidationError("CSV export contains no rating records.")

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
        if len(r) < 13:
            continue
        cid = r[0]
        try:
            req_idx = int(r[4])
        except ValueError:
            req_idx = 0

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

        cases_dict[cid]["ratings_a"]["requirements_map"][req_idx] = a_fid
        cases_dict[cid]["ratings_b"]["requirements_map"][req_idx] = b_fid

    responses: list[dict[str, Any]] = []
    for cdata in cases_dict.values():
        reqs_a_map = cdata["ratings_a"].pop("requirements_map")
        reqs_b_map = cdata["ratings_b"].pop("requirements_map")

        max_idx = max(list(reqs_a_map.keys()) + list(reqs_b_map.keys()) + [-1])
        reqs_a = [reqs_a_map.get(i, "") for i in range(max_idx + 1)]
        reqs_b = [reqs_b_map.get(i, "") for i in range(max_idx + 1)]

        cdata["ratings_a"]["requirements"] = reqs_a
        cdata["ratings_b"]["requirements"] = reqs_b
        responses.append(cdata)

    return {
        "page_version": page_version,
        "seed": seed,
        "timestamp": timestamp,
        "rater_id": "csv_rater",
        "responses": responses,
    }


def verify_evaluation_integrity(
    rater_data: dict[str, Any],
    blinding_key: dict[str, Any],
    prompts_data: list[dict[str, Any]],
    expected_page_version: str = "1.0.0",
) -> None:
    """Execute Verifications 1, 2, and 3 from Spec Section 5.

    Stage 1: Validate seed match.
    Stage 2: Validate all 50 cases answered and requirement counts match.
    Stage 3: Validate page version and enum values.

    Args:
        rater_data: Parsed rater export dictionary.
        blinding_key: Loaded blinding key dictionary.
        prompts_data: Ground truth prompt definitions list.
        expected_page_version: Expected page version string.

    Raises:
        ValidationError: On seed mismatch or version error.
        IncompleteEvaluationError: On missing case or missing rating.
        InvalidEnumError: On unrecognized enum value.
    """
    # Verification 1: Seed match
    export_seed = rater_data.get("seed")
    key_seed = blinding_key.get("seed")
    if export_seed != key_seed:
        raise ValidationError(
            f"Seed mismatch: Rater export seed ({export_seed}) does not match "
            f"blinding key seed ({key_seed})."
        )

    # Verification 3 (Header / Version)
    page_version = rater_data.get("page_version")
    if page_version != expected_page_version:
        raise ValidationError(
            f"Page version mismatch: Expected '{expected_page_version}', got '{page_version}'."
        )

    responses = rater_data.get("responses")
    if not isinstance(responses, list):
        raise IncompleteEvaluationError("Rater export contains no responses array.")

    resp_map = {r.get("case_id"): r for r in responses if isinstance(r, dict)}

    prompt_map = {p["id"]: p for p in prompts_data}

    # Verification 2: Check all prompts are answered
    if len(resp_map) < len(prompt_map):
        raise IncompleteEvaluationError(
            f"Incomplete evaluation: Expected {len(prompt_map)} answered cases, "
            f"but found {len(resp_map)} in export."
        )

    for cid, p in prompt_map.items():
        if cid not in resp_map:
            raise IncompleteEvaluationError(f"Missing evaluation case: '{cid}'.")

        r = resp_map[cid]
        reqs_expected = p.get("checkable_requirements", [])
        num_reqs = len(reqs_expected)

        # Check candidate A
        ra = r.get("ratings_a") or {}
        rb = r.get("ratings_b") or {}

        reqs_a = ra.get("requirements") or []
        reqs_b = rb.get("requirements") or []

        if len(reqs_a) != num_reqs:
            raise IncompleteEvaluationError(
                f"Case '{cid}' Candidate A requirement count mismatch: "
                f"expected {num_reqs}, got {len(reqs_a)}."
            )
        if len(reqs_b) != num_reqs:
            raise IncompleteEvaluationError(
                f"Case '{cid}' Candidate B requirement count mismatch: "
                f"expected {num_reqs}, got {len(reqs_b)}."
            )

        # Check for unselected / empty fields
        for idx, val in enumerate(reqs_a):
            if not val:
                raise IncompleteEvaluationError(
                    f"Case '{cid}' Candidate A requirement {idx} unanswered."
                )
            if val not in ALLOWED_REQUIREMENT_FIDELITY:
                raise InvalidEnumError(
                    f"Invalid requirement fidelity '{val}' in case '{cid}' (Candidate A)."
                )

        for idx, val in enumerate(reqs_b):
            if not val:
                raise IncompleteEvaluationError(
                    f"Case '{cid}' Candidate B requirement {idx} unanswered."
                )
            if val not in ALLOWED_REQUIREMENT_FIDELITY:
                raise InvalidEnumError(
                    f"Invalid requirement fidelity '{val}' in case '{cid}' (Candidate B)."
                )

        art_a = ra.get("artefact")
        art_b = rb.get("artefact")
        if not art_a:
            raise IncompleteEvaluationError(f"Case '{cid}' Candidate A artefact severity missing.")
        if art_a not in ALLOWED_ARTEFACT_SEVERITY:
            raise InvalidEnumError(f"Invalid artefact severity '{art_a}' in case '{cid}' (A).")
        if not art_b:
            raise IncompleteEvaluationError(f"Case '{cid}' Candidate B artefact severity missing.")
        if art_b not in ALLOWED_ARTEFACT_SEVERITY:
            raise InvalidEnumError(f"Invalid artefact severity '{art_b}' in case '{cid}' (B).")

        use_a = ra.get("usable")
        use_b = rb.get("usable")
        if not use_a:
            raise IncompleteEvaluationError(f"Case '{cid}' Candidate A usability rating missing.")
        if use_a not in ALLOWED_USABILITY:
            raise InvalidEnumError(f"Invalid usability rating '{use_a}' in case '{cid}' (A).")
        if not use_b:
            raise IncompleteEvaluationError(f"Case '{cid}' Candidate B usability rating missing.")
        if use_b not in ALLOWED_USABILITY:
            raise InvalidEnumError(f"Invalid usability rating '{use_b}' in case '{cid}' (B).")

        pres = r.get("exterior_preservation")
        if not pres:
            raise IncompleteEvaluationError(f"Case '{cid}' exterior preservation missing.")
        if pres not in ALLOWED_EXTERIOR_PRESERVATION:
            raise InvalidEnumError(
                f"Invalid exterior preservation rating '{pres}' in case '{cid}'."
            )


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

    unblinded_list: list[dict[str, Any]] = []
    for resp in rater_responses:
        cid = resp["case_id"]
        assignment = ab_map.get(cid)
        if not assignment:
            raise ValidationError(f"Missing blinding assignment for case '{cid}'.")

        # Handle either {"A": "generation", "B": "correction"} or string assignment
        if isinstance(assignment, dict):
            a_role = assignment.get("A")
        elif isinstance(assignment, str):
            a_role = "generation" if "gen" in assignment.lower() else "correction"
        else:
            raise ValidationError(f"Invalid assignment format for case '{cid}': {assignment}")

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
            }
        )

    return unblinded_list


def compute_protocol_metrics(
    unblinded_cases: list[dict[str, Any]],
    prompts_data: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Compute protocol metrics across Generation, Correction, and E2E planes.

    Implements exact formulas from QUALITY_ACCEPTANCE_PROTOCOL.md Sections 2 and 3:
      - M_req_sat: Generation Requirement Satisfaction
      - R_usable_gen: Usable Generation Rate
      - R_clean_gen: Clean Artefact Rate
      - R_repair: Defect Repair Rate
      - R_preserve: Exterior Preservation Rate
      - R_usable_corr: Usable Correction Rate
      - R_usable_e2e: End-to-End Usable Rate
      - R_noop: Validated No-Op Accuracy
      - delta_y: Net Usability Yield

    Args:
        unblinded_cases: List of unblinded case records.
        prompts_data: Ground truth prompt definitions list.

    Returns:
        Dictionary of metric results containing count (k), sample size (n),
        observed rate, 95% Clopper-Pearson lower bound, and status against target.
    """
    total_cases = len(unblinded_cases)
    prompt_map = {p["id"]: p for p in prompts_data}

    # Spec Section 5 Verification 2: Every case present and each case requirement count
    # equal to the checkable requirements in E2E_PROMPTS.json
    if total_cases < len(prompt_map):
        raise IncompleteEvaluationError(
            f"Incomplete evaluation: Expected {len(prompt_map)} cases, but got {total_cases}."
        )

    cases_by_id = {c["case_id"]: c for c in unblinded_cases}
    for pid, p_def in prompt_map.items():
        if pid not in cases_by_id:
            raise IncompleteEvaluationError(f"Missing evaluation case: '{pid}'.")
        c = cases_by_id[pid]
        expected_req_count = len(p_def.get("checkable_requirements", []))
        gen_reqs = c.get("ratings_gen", {}).get("requirements", [])
        corr_reqs = c.get("ratings_corr", {}).get("requirements", [])
        if len(gen_reqs) != expected_req_count:
            raise IncompleteEvaluationError(
                f"Case '{pid}' generation requirement count mismatch: "
                f"expected {expected_req_count}, got {len(gen_reqs)}."
            )
        if len(corr_reqs) != expected_req_count:
            raise IncompleteEvaluationError(
                f"Case '{pid}' correction requirement count mismatch: "
                f"expected {expected_req_count}, got {len(corr_reqs)}."
            )

    # 1. Generation Requirement Satisfaction (M_req_sat)
    total_req_count = 0
    satisfied_score = 0.0
    for c in unblinded_cases:
        gen_reqs = c["ratings_gen"].get("requirements", [])
        total_req_count += len(gen_reqs)
        for r_fid in gen_reqs:
            if r_fid == "satisfied":
                satisfied_score += 1.0
            elif r_fid == "partly":
                satisfied_score += 0.5

    m_req_sat_rate = (satisfied_score / total_req_count) if total_req_count > 0 else 0.0
    m_req_sat_cp = (
        clopper_pearson_lower_bound(satisfied_score, total_req_count, alpha=0.05)
        if total_req_count > 0
        else 0.0
    )

    # 2. Usable Generation Rate (R_usable_gen)
    usable_gen_count = sum(1 for c in unblinded_cases if c["ratings_gen"].get("usable") == "usable")
    r_usable_gen_rate = usable_gen_count / total_cases if total_cases > 0 else 0.0
    r_usable_gen_cp = (
        clopper_pearson_lower_bound(usable_gen_count, total_cases, alpha=0.05)
        if total_cases > 0
        else 0.0
    )

    # 3. Clean Artefact Rate (R_clean_gen)
    clean_gen_count = sum(1 for c in unblinded_cases if c["ratings_gen"].get("artefact") == "none")
    r_clean_gen_rate = clean_gen_count / total_cases if total_cases > 0 else 0.0
    r_clean_gen_cp = (
        clopper_pearson_lower_bound(clean_gen_count, total_cases, alpha=0.05)
        if total_cases > 0
        else 0.0
    )

    # 4. Defect Repair Rate (R_repair)
    defect_count = 0
    repaired_count = 0
    for c in unblinded_cases:
        gen_reqs = c["ratings_gen"].get("requirements", [])
        corr_reqs = c["ratings_corr"].get("requirements", [])
        for g_r, c_r in zip(gen_reqs, corr_reqs, strict=True):
            if g_r != "satisfied":
                defect_count += 1
                if c_r == "satisfied":
                    repaired_count += 1

    r_repair_rate = (repaired_count / defect_count) if defect_count > 0 else 1.0
    r_repair_cp = (
        clopper_pearson_lower_bound(repaired_count, defect_count, alpha=0.05)
        if defect_count > 0
        else 1.0
    )

    # 5. Exterior Preservation Rate (R_preserve)
    edited_count = 0
    preserved_count = 0
    for c in unblinded_cases:
        pres = c.get("exterior_preservation")
        # Global edits or not_applicable are excluded from edited denominator
        if pres != "not_applicable":
            edited_count += 1
            if pres == "preserved":
                preserved_count += 1

    r_preserve_rate = (preserved_count / edited_count) if edited_count > 0 else 1.0
    r_preserve_cp = (
        clopper_pearson_lower_bound(preserved_count, edited_count, alpha=0.05)
        if edited_count > 0
        else 1.0
    )

    # 6. Usable Correction Rate (R_usable_corr)
    usable_corr_count = sum(
        1 for c in unblinded_cases if c["ratings_corr"].get("usable") == "usable"
    )
    r_usable_corr_rate = usable_corr_count / total_cases if total_cases > 0 else 0.0
    r_usable_corr_cp = (
        clopper_pearson_lower_bound(usable_corr_count, total_cases, alpha=0.05)
        if total_cases > 0
        else 0.0
    )

    # 7. End-to-End Usable Rate (R_usable_e2e)
    # Delivered candidate is the pipeline final image (Correction plane candidate)
    usable_e2e_count = usable_corr_count
    r_usable_e2e_rate = r_usable_corr_rate
    r_usable_e2e_cp = r_usable_corr_cp

    # 8. Validated No-Op Accuracy (R_noop)
    # Clean generation count: artefact == 'none' and all requirements satisfied
    clean_generations = 0
    noop_success_count = 0
    for c in unblinded_cases:
        gen_reqs = c["ratings_gen"].get("requirements", [])
        all_sat = all(r == "satisfied" for r in gen_reqs)
        is_clean_gen = (c["ratings_gen"].get("artefact") == "none") and all_sat
        if is_clean_gen:
            clean_generations += 1
            # Check pipeline decision
            arm = c.get("hidden_arm_identity") or {}
            route = str(arm.get("route_id", "")).lower()
            hashes = arm.get("hashes") or {}
            is_noop = (
                route in ("noop", "no_op", "no-op")
                or (
                    hashes.get("generation")
                    and hashes.get("generation") == hashes.get("correction")
                )
                or (hashes.get("raw") and hashes.get("raw") == hashes.get("corrected"))
                or (
                    c["ratings_gen"] == c["ratings_corr"]
                    and c["exterior_preservation"] == "preserved"
                )
            )
            if is_noop:
                noop_success_count += 1

    r_noop_rate = (noop_success_count / clean_generations) if clean_generations > 0 else 1.0
    r_noop_cp = (
        clopper_pearson_lower_bound(noop_success_count, clean_generations, alpha=0.05)
        if clean_generations > 0
        else 1.0
    )

    # 9. Net Usability Yield (Delta Y)
    delta_y = r_usable_e2e_rate - r_usable_gen_rate

    metrics: dict[str, dict[str, Any]] = {
        "m_req_sat": {
            "name": "Generation Requirement Satisfaction",
            "k": satisfied_score,
            "n": total_req_count,
            "observed_rate": m_req_sat_rate,
            "cp_lower_bound_95": m_req_sat_cp,
            "target": 0.850,
            "target_cp": 0.798,
        },
        "r_usable_gen": {
            "name": "Usable Generation Rate",
            "k": usable_gen_count,
            "n": total_cases,
            "observed_rate": r_usable_gen_rate,
            "cp_lower_bound_95": r_usable_gen_cp,
            "target": 0.700,
            "target_cp": 0.576,
        },
        "r_clean_gen": {
            "name": "Clean Artefact Rate",
            "k": clean_gen_count,
            "n": total_cases,
            "observed_rate": r_clean_gen_rate,
            "cp_lower_bound_95": r_clean_gen_cp,
            "target": None,
            "target_cp": None,
        },
        "r_repair": {
            "name": "Defect Repair Rate",
            "k": repaired_count,
            "n": defect_count,
            "observed_rate": r_repair_rate,
            "cp_lower_bound_95": r_repair_cp,
            "target": 0.700,
            "target_cp": 0.508,
        },
        "r_preserve": {
            "name": "Exterior Preservation Rate",
            "k": preserved_count,
            "n": edited_count,
            "observed_rate": r_preserve_rate,
            "cp_lower_bound_95": r_preserve_cp,
            "target": 0.850,
            "target_cp": 0.683,
        },
        "r_usable_corr": {
            "name": "Usable Correction Rate",
            "k": usable_corr_count,
            "n": total_cases,
            "observed_rate": r_usable_corr_rate,
            "cp_lower_bound_95": r_usable_corr_cp,
            "target": None,
            "target_cp": None,
        },
        "r_usable_e2e": {
            "name": "End-to-End Usable Rate",
            "k": usable_e2e_count,
            "n": total_cases,
            "observed_rate": r_usable_e2e_rate,
            "cp_lower_bound_95": r_usable_e2e_cp,
            "target": 0.800,
            "target_cp": 0.688,
        },
        "r_noop": {
            "name": "Validated No-Op Accuracy",
            "k": noop_success_count,
            "n": clean_generations,
            "observed_rate": r_noop_rate,
            "cp_lower_bound_95": r_noop_cp,
            "target": 0.900,
            "target_cp": 0.758,
        },
        "delta_y": {
            "name": "Net Usability Yield",
            "k": None,
            "n": total_cases,
            "observed_rate": delta_y,
            "cp_lower_bound_95": None,
            "target": 0.0,
            "target_cp": None,
        },
    }

    # Assess status against pre-registered targets (Decision 186 judges on observed rate)
    for m_info in metrics.values():
        target = m_info["target"]
        if target is not None:
            m_info["passed"] = m_info["observed_rate"] >= target
        else:
            m_info["passed"] = True

    return metrics


def generate_markdown_report(
    metrics: dict[str, dict[str, Any]],
    rater_id: str,
    seed: int,
    page_version: str,
    timestamp: str,
) -> str:
    """Format evaluation metrics into an audit-ready Markdown report.

    Per Decision 186: R3 is judged on observed rates over the 50 prompts,
    with exact 1-sided 95% Clopper-Pearson lower bounds reported beside them.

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
        "# R3-E2E Quality Acceptance Audit Report",
        "",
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
            "Observed Rate | 95% CP Lower Bound | Target Threshold | Gate Status |"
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
        obs_rate = (
            f"{data['observed_rate'] * 100:.1f}%"
            if key != "delta_y"
            else f"{data['observed_rate'] * 100:+.1f}%"
        )

        if data["cp_lower_bound_95"] is not None:
            cp_str = f"{data['cp_lower_bound_95'] * 100:.1f}%"
        else:
            cp_str = "-"

        if data["target"] is not None:
            tgt_str = f"≥ {data['target'] * 100:.1f}%"
            status_str = "PASS" if data["passed"] else "**SHORTFALL**"
        else:
            tgt_str = "-"
            status_str = "INFO"

        lines.append(
            f"| {name} | {n_str} | {k_str} | {obs_rate} | {cp_str} | {tgt_str} | {status_str} |"
        )

    lines.extend(
        [
            "",
            "## Gate Decision & Attribution Policy",
            "",
            "Per pre-registered Protocol section 4 (decision 185, N045):",
            "- If all pre-registered targets are met, R3-E2E quality acceptance passes.",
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
    effective_root = Path(root_dir or Path.cwd()).resolve()

    res_ratings = validate_path_containment(ratings_path, effective_root)
    res_key = validate_path_containment(blinding_key_path, effective_root)
    res_prompts = validate_path_containment(prompts_path, effective_root)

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
    with open(res_prompts, encoding="utf-8") as f:
        prompts_data = json.load(f)

    # Stages 1, 2, 3 Verifications
    verify_evaluation_integrity(
        rater_data=rater_data,
        blinding_key=blinding_key,
        prompts_data=prompts_data,
        expected_page_version="1.0.0",
    )

    # Stage 4: Un-blinding Join
    unblinded_cases = unblind_responses(
        rater_responses=rater_data["responses"],
        blinding_key=blinding_key,
    )

    # Stage 5: Metric Computations
    metrics = compute_protocol_metrics(unblinded_cases, prompts_data)

    report_markdown = generate_markdown_report(
        metrics=metrics,
        rater_id=rater_data.get("rater_id", "user"),
        seed=blinding_key.get("seed", 0),
        page_version=rater_data.get("page_version", "1.0.0"),
        timestamp=rater_data.get("timestamp", ""),
    )

    unblinded_payload = {
        "metadata": {
            "page_version": rater_data.get("page_version", "1.0.0"),
            "seed": blinding_key.get("seed"),
            "timestamp": rater_data.get("timestamp"),
            "rater_id": rater_data.get("rater_id"),
        },
        "metrics": metrics,
        "cases": unblinded_cases,
    }

    if output_json_path:
        res_out_json = validate_path_containment(output_json_path, effective_root)
        res_out_json.parent.mkdir(parents=True, exist_ok=True)
        with open(res_out_json, "w", encoding="utf-8") as f:
            json.dump(unblinded_payload, f, indent=2, sort_keys=True)

    if output_report_path:
        res_out_rep = validate_path_containment(output_report_path, effective_root)
        res_out_rep.parent.mkdir(parents=True, exist_ok=True)
        with open(res_out_rep, "w", encoding="utf-8") as f:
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
        required=True,
        help="Path to E2E_PROMPTS.json file.",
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
        default=".",
        help="Configured root boundary directory for path containment check.",
    )

    args = parser.parse_args()

    try:
        _, report_md = unblind_and_evaluate(
            ratings_path=args.ratings,
            blinding_key_path=args.blinding_key,
            prompts_path=args.prompts,
            output_json_path=args.output_json,
            output_report_path=args.output_report,
            root_dir=args.root_dir,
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
        FileNotFoundError,
    ) as err:
        print(f"Evaluation Error: {err}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
