"""Switch a committed profile's labelled partial result off (decision 499(2)).

The dev, Linux H200 and correction-service profiles allow a partial result, which needs the
automatic review mode. A test that reviews by a person (or removes the correction block) turns
the deployment switch and the generation ceiling off first, so it keeps testing what it names.
"""

from __future__ import annotations

from typing import Any


def without_partial_results(payload: dict[str, Any]) -> dict[str, Any]:
    payload["policy"]["allow_partial_result"] = False
    correction = (payload.get("generation_pipeline") or {}).get("correction")
    if correction is not None:
        correction["permissions"]["partial_result"] = False
    return payload
