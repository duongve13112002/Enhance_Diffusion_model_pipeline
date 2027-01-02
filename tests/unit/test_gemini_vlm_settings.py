"""R3-VLMN-R3 A1: the ``gemini_vlm`` profile block (decisions 450, 456, 457, 458, 475).

Every field has an override test and a refusal test; the runtime cross-checks (approved and
reviewed model, cloud policy, own ledger) have their own refusals. CPU only: no key is read, no
file besides the committed profiles and the example overlay, no network.
"""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.call_limits import CALL_LIMIT_KEYS, CALL_LIMIT_MAPPING_KEYS, UNLIMITED_WORDS
from image_correction.config import RuntimeSettings, UniqueKeySafeLoader
from image_correction.gemini_vlm_settings import (
    GEMINI_VLM_STAGES,
    GeminiVlmError,
    GeminiVlmSettings,
)
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT
from tests.unit.gemini_vlm_fixtures import MODEL, raw_settings, with_changes

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/gemini-vlm.example.yaml"
IMAGES = {
    "image_transfer": {
        "max_transfer_bytes": 4_194_304,
        "max_edge_px": 1024,
        "min_edge_px": 256,
        "max_aspect_error": 0.01,
    },
    "max_images_per_call": 3,
    "image_tokens_upper": 2000,
}
OTHER_MODEL = "gemini-3.1-flash-lite-image"
OTHER_PRICE = {
    "standard": {"input": 3.0, "cached_input": 1.0, "output": 5.0},
    "long_prompt": {
        "input": 4.0,
        "cached_input": 2.0,
        "output": 6.0,
        "over_prompt_tokens": 200_000,
    },
}


def build(**changes: Any) -> GeminiVlmSettings:
    return GeminiVlmSettings.model_validate(with_changes(changes))


def with_images(**changes: Any) -> dict[str, Any]:
    return with_changes({"send_images": True, "images": copy.deepcopy(IMAGES), **changes})


# ----------------------------------------------------------------------------- the whole block


def test_the_test_profile_validates_and_derives_the_limit_table() -> None:
    settings = build()

    assert settings.enabled and settings.model == MODEL and settings.stages == ("concept_select",)
    assert settings.data_boundary == "third_party" and settings.images is None
    limits = settings.arm_limits()
    assert (limits.window_calls, limits.calls_per_job) == (50, 4)
    assert (limits.calls_per_day, limits.calls_per_key_per_day) == (20, 20)
    assert limits.ledger_path == "runs/gemini-vlm/call-ledger.sqlite3"
    assert limits.granted_roles == ("concept_select",)


def test_the_credential_path_is_never_printed() -> None:
    settings = build()

    assert ".secrets" not in repr(settings) and ".secrets" not in str(settings)


def paths_of(node: Any, prefix: tuple[str, ...] = ()) -> list[tuple[str, ...]]:
    """Every key path of the nested profile, parents before children."""

    found: list[tuple[str, ...]] = []
    if isinstance(node, dict):
        for key, value in node.items():
            found.append((*prefix, key))
            found.extend(paths_of(value, (*prefix, key)))
    return found


def without(raw: dict[str, Any], path: tuple[str, ...]) -> dict[str, Any]:
    result = copy.deepcopy(raw)
    node = result
    for part in path[:-1]:
        node = node[part]
    del node[path[-1]]
    return result


# Free-form mapping keys (a calendar month, a model id) are data, not fields.
def is_field_path(path: tuple[str, ...]) -> bool:
    return not (len(path) >= 3 and path[:2] == ("usd", "monthly_credit_usd"))


@pytest.mark.parametrize(
    "raw",
    [raw_settings(), with_images()],
    ids=["no-images", "images"],
)
def test_a_missing_field_is_refused_at_every_level_and_never_defaulted(raw: dict[str, Any]) -> None:
    paths = [path for path in paths_of(raw) if is_field_path(path)]
    assert len(paths) >= 35

    for path in paths:
        with pytest.raises(ValidationError):
            GeminiVlmSettings.model_validate(without(raw, path))


@pytest.mark.parametrize(
    "where", [(), ("window",), ("usd",), ("ledger",), ("usd", "prices_usd_per_mtok", MODEL)]
)
def test_an_unknown_field_is_refused_at_every_level(where: tuple[str, ...]) -> None:
    raw = raw_settings()
    node = raw
    for part in where:
        node = node[part]
    node["surprise"] = 1

    with pytest.raises(ValidationError):
        GeminiVlmSettings.model_validate(raw)


def test_an_unknown_field_is_refused_inside_the_images_block() -> None:
    raw = with_images()
    raw["images"]["surprise"] = 1

    with pytest.raises(ValidationError):
        GeminiVlmSettings.model_validate(raw)


# ----------------------------------------------------------------------------- overrides
# One row per profile value: a non-default value that validates and is read back from the block.


def _long_over(s: GeminiVlmSettings) -> object:
    tier = s.usd.prices_usd_per_mtok[MODEL].long_prompt
    return tier.over_prompt_tokens  # type: ignore[union-attr]


OVERRIDES: list[tuple[str, dict[str, Any], Callable[[GeminiVlmSettings], object], object]] = [
    ("enabled", {"enabled": False}, lambda s: s.enabled, False),
    (
        "model",
        {"model": OTHER_MODEL, "usd.prices_usd_per_mtok": {OTHER_MODEL: OTHER_PRICE}},
        lambda s: s.model,
        OTHER_MODEL,
    ),
    (
        "api_key_file",
        {"api_key_file": ".secrets/other-vlm.key"},
        lambda s: s.api_key_file,
        ".secrets/other-vlm.key",
    ),
    (
        "api_key_file-dot-slash",
        {"api_key_file": "./.secrets/k"},
        lambda s: s.api_key_file,
        "./.secrets/k",
    ),
    ("stages", {"stages": ["concept_select"]}, lambda s: s.stages, ("concept_select",)),
    ("timeout_seconds", {"timeout_seconds": 12.5}, lambda s: s.timeout_seconds, 12.5),
    ("max_response_bytes", {"max_response_bytes": 2048}, lambda s: s.max_response_bytes, 2048),
    ("max_output_tokens", {"max_output_tokens": 100}, lambda s: s.max_output_tokens, 100),
    ("thinking_level", {"thinking_level": "high"}, lambda s: s.thinking_level, "high"),
    ("thinking_level-null", {"thinking_level": None}, lambda s: s.thinking_level, None),
    (
        "thinking_tokens_upper",
        {"thinking_tokens_upper": 0},
        lambda s: s.thinking_tokens_upper,
        0,
    ),
    (
        "sampling_temperature",
        {"sampling_temperature": 1.5},
        lambda s: s.sampling_temperature,
        1.5,
    ),
    (
        "sampling_temperature-null",
        {"sampling_temperature": None},
        lambda s: s.sampling_temperature,
        None,
    ),
    ("max_calls_per_job", {"max_calls_per_job": 1}, lambda s: s.max_calls_per_job, 1),
    (
        "max_calls_per_job-null",
        {"max_calls_per_job": None, "max_calls_per_day": None, "max_calls_per_key_per_day": None},
        lambda s: s.max_calls_per_job,
        None,
    ),
    (
        "max_calls_per_day",
        {"max_calls_per_day": 7, "stage_limits": {"concept_select": 7}},
        lambda s: s.max_calls_per_day,
        7,
    ),
    (
        "max_calls_per_day-null",
        {"max_calls_per_day": None, "max_calls_per_key_per_day": None},
        lambda s: s.max_calls_per_day,
        None,
    ),
    (
        "max_calls_per_key_per_day",
        {"max_calls_per_key_per_day": 99},
        lambda s: s.max_calls_per_key_per_day,
        99,
    ),
    (
        "stage_limits",
        {"stage_limits": {"concept_select": 3}},
        lambda s: s.stage_limit("concept_select"),
        3,
    ),
    (
        "stage_limits-null",
        {
            "stage_limits": {"concept_select": None},
            "max_calls_per_job": None,
            "max_calls_per_day": None,
            "max_calls_per_key_per_day": None,
        },
        lambda s: s.stage_limit("concept_select"),
        None,
    ),
    ("max_api_errors", {"max_api_errors": 1}, lambda s: s.max_api_errors, 1),
    ("day_window_seconds", {"day_window_seconds": 3600}, lambda s: s.day_window_seconds, 3600),
    (
        "transport.trust_env",
        {"transport.trust_env": True},
        lambda s: s.transport.trust_env,
        True,
    ),
    (
        "transport.max_retries",
        {"transport.max_retries": 2},
        lambda s: (s.transport.max_retries, s.attempts_per_call),
        (2, 3),
    ),
    (
        "transport.max_retry_after_seconds",
        {"transport.max_retry_after_seconds": 7.5},
        lambda s: s.transport.max_retry_after_seconds,
        7.5,
    ),
    (
        "window.authorizing_decision",
        {"window.authorizing_decision": "999"},
        lambda s: s.window.authorizing_decision,
        "999",
    ),
    (
        "window.arm_id",
        {"window.arm_id": "gemini_other-arm"},
        lambda s: s.window.arm_id,
        "gemini_other-arm",
    ),
    (
        "window.max_window_calls",
        {"window.max_window_calls": 3},
        lambda s: s.window.max_window_calls,
        3,
    ),
    (
        "window.max_window_calls-null",
        {"window.max_window_calls": None},
        lambda s: s.window.max_window_calls,
        None,
    ),
    (
        "window.job_manifest_path",
        {"window.job_manifest_path": "configs/evaluation/other.json"},
        lambda s: s.window.job_manifest_path,
        "configs/evaluation/other.json",
    ),
    (
        "window.job_manifest_sha256",
        {"window.job_manifest_sha256": "ab" * 32},
        lambda s: s.window.job_manifest_sha256,
        "ab" * 32,
    ),
    (
        "usd.time_zone",
        {"usd.time_zone": "Europe/Berlin"},
        lambda s: s.usd.time_zone,
        "Europe/Berlin",
    ),
    ("usd.pacing", {"usd.pacing": "even_daily"}, lambda s: s.usd.pacing, "even_daily"),
    (
        "usd.monthly_credit_usd",
        {"usd.monthly_credit_usd": {"2034-01": 0.0, "2034-02": None, "2034-03": 12.5}},
        lambda s: s.usd.monthly_credit_usd,
        {"2034-01": 0.0, "2034-02": None, "2034-03": 12.5},
    ),
    (
        "usd.prices.standard",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 0.25, "cached_input": 0.0, "output": 1.5},
                    "long_prompt": None,
                }
            }
        },
        lambda s: s.usd.prices_usd_per_mtok[MODEL].standard.output,
        1.5,
    ),
    (
        "usd.prices.long_prompt",
        {"usd.prices_usd_per_mtok": {MODEL: OTHER_PRICE}},
        _long_over,
        200_000,
    ),
    (
        "ledger.sqlite_driver",
        {"ledger.sqlite_driver": "stdlib", "ledger.sqlite_accepted_risk": "test-only risk"},
        lambda s: s.ledger.sqlite_driver,
        "stdlib",
    ),
    (
        "ledger.sqlite_minimum_version",
        {"ledger.sqlite_minimum_version": "3.50.0"},
        lambda s: s.ledger.sqlite_minimum_version,
        "3.50.0",
    ),
    (
        "ledger.path-tmp",
        {"ledger.path": ".tmp/g/ledger.sqlite3"},
        lambda s: s.ledger.path,
        ".tmp/g/ledger.sqlite3",
    ),
    (
        "ledger.path-runs",
        {"ledger.path": "runs/g.sqlite3"},
        lambda s: s.ledger.path,
        "runs/g.sqlite3",
    ),
    (
        "ledger.busy_timeout_ms",
        {"ledger.busy_timeout_ms": 1},
        lambda s: s.ledger.busy_timeout_ms,
        1,
    ),
]


@pytest.mark.parametrize(
    ("name", "changes", "read", "expected"), OVERRIDES, ids=[row[0] for row in OVERRIDES]
)
def test_every_profile_value_takes_a_non_default_value(
    name: str,
    changes: dict[str, Any],
    read: Callable[[GeminiVlmSettings], object],
    expected: object,
) -> None:
    del name
    assert read(build(**changes)) == expected


def test_the_images_block_takes_its_own_values() -> None:
    settings = GeminiVlmSettings.model_validate(with_images())

    assert settings.send_images and settings.images is not None
    assert settings.images.max_images_per_call == 3 and settings.images.image_tokens_upper == 2000
    assert settings.images.image_transfer.max_edge_px == 1024

    other = with_images()
    other["images"]["max_images_per_call"] = 14
    other["images"]["image_tokens_upper"] = 5
    other["images"]["image_transfer"]["max_edge_px"] = 2048
    changed = GeminiVlmSettings.model_validate(other).images
    assert changed is not None
    assert (changed.max_images_per_call, changed.image_tokens_upper) == (14, 5)
    assert changed.image_transfer.max_edge_px == 2048


def test_a_second_price_row_beside_the_models_is_kept() -> None:
    raw = raw_settings()
    raw["usd"]["prices_usd_per_mtok"][OTHER_MODEL] = OTHER_PRICE

    settings = GeminiVlmSettings.model_validate(raw)

    assert set(settings.usd.prices_usd_per_mtok) == {MODEL, OTHER_MODEL}


# ----------------------------------------------------------------------------- refusals

REFUSALS: list[tuple[str, dict[str, Any]]] = [
    ("enabled-string", {"enabled": "yes"}),
    ("enabled-int", {"enabled": 1}),
    ("enabled-null", {"enabled": None}),
    ("model-other-family", {"model": "claude-haiku-5-5"}),
    ("model-retired-api-spelling", {"model": "gemini-api"}),
    ("model-uppercase", {"model": "Gemini-3.1-flash-lite"}),
    ("model-empty-suffix", {"model": "gemini-"}),
    ("model-without-price-row", {"model": OTHER_MODEL}),
    ("model-int", {"model": 3}),
    ("key-absolute", {"api_key_file": "/etc/.secrets/k"}),
    ("key-windows-drive", {"api_key_file": "C:/.secrets/k"}),
    ("key-nested", {"api_key_file": ".secrets/sub/k"}),
    ("key-traversal", {"api_key_file": ".secrets/../k"}),
    ("key-other-dir", {"api_key_file": "secrets/k"}),
    ("key-directory-itself", {"api_key_file": ".secrets"}),
    ("key-configs", {"api_key_file": "configs/k"}),
    ("key-empty", {"api_key_file": ""}),
    ("boundary-local", {"data_boundary": "local"}),
    ("boundary-case", {"data_boundary": "Third_Party"}),
    ("boundary-empty", {"data_boundary": ""}),
    ("boundary-null", {"data_boundary": None}),
    ("stages-empty", {"stages": []}),
    ("stages-unknown", {"stages": ["verification"]}),
    ("stages-repeat", {"stages": ["concept_select", "concept_select"]}),
    ("stages-string", {"stages": "concept_select"}),
    ("timeout-zero", {"timeout_seconds": 0.0}),
    ("timeout-negative", {"timeout_seconds": -1.0}),
    ("timeout-string", {"timeout_seconds": "30"}),
    ("timeout-null", {"timeout_seconds": None}),
    ("response-bytes-zero", {"max_response_bytes": 0}),
    ("response-bytes-bool", {"max_response_bytes": True}),
    ("response-bytes-float", {"max_response_bytes": 4096.0}),
    ("response-bytes-null", {"max_response_bytes": None}),
    ("output-tokens-zero", {"max_output_tokens": 0}),
    ("output-tokens-bool", {"max_output_tokens": True}),
    ("output-tokens-string", {"max_output_tokens": "500"}),
    ("output-tokens-null", {"max_output_tokens": None}),
    ("thinking-level-unknown", {"thinking_level": "extreme"}),
    ("thinking-level-case", {"thinking_level": "High"}),
    ("thinking-level-int", {"thinking_level": 1}),
    ("thinking-tokens-negative", {"thinking_tokens_upper": -1}),
    ("thinking-tokens-bool", {"thinking_tokens_upper": True}),
    ("thinking-tokens-null", {"thinking_tokens_upper": None}),
    ("temperature-negative", {"sampling_temperature": -0.1}),
    ("temperature-above-two", {"sampling_temperature": 2.1}),
    ("temperature-string", {"sampling_temperature": "0.0"}),
    ("send_images-string", {"send_images": "true"}),
    ("send_images-on-without-block", {"send_images": True}),
    ("images-block-without-send", {"images": copy.deepcopy(IMAGES)}),
    ("job-zero", {"max_calls_per_job": 0}),
    ("job-negative", {"max_calls_per_job": -1}),
    ("job-bool", {"max_calls_per_job": True}),
    ("job-float", {"max_calls_per_job": 2.0}),
    ("job-string", {"max_calls_per_job": "4"}),
    ("job-none-word", {"max_calls_per_job": "None"}),
    ("job-over-storage", {"max_calls_per_job": 2**63}),
    ("day-zero", {"max_calls_per_day": 0}),
    ("day-bool", {"max_calls_per_day": False}),
    ("key-day-zero", {"max_calls_per_key_per_day": 0}),
    ("key-day-string", {"max_calls_per_key_per_day": "20"}),
    ("job-above-day", {"max_calls_per_job": 21}),
    ("job-unlimited-in-finite-day", {"max_calls_per_job": None}),
    (
        "day-above-key-day",
        {"max_calls_per_day": 21, "max_calls_per_job": 4, "max_calls_per_key_per_day": 20},
    ),
    ("day-unlimited-in-finite-key-day", {"max_calls_per_day": None}),
    ("stage-above-day", {"stage_limits": {"concept_select": 21}}),
    ("stage-unlimited-in-finite-day", {"stage_limits": {"concept_select": None}}),
    ("stage-limits-empty", {"stage_limits": {}}),
    ("stage-limits-unknown-stage", {"stage_limits": {"concept_select": 1, "verification": 1}}),
    ("stage-limits-only-unknown-stage", {"stage_limits": {"verification": 1}}),
    ("stage-limit-zero", {"stage_limits": {"concept_select": 0}}),
    ("stage-limit-string", {"stage_limits": {"concept_select": "none"}}),
    ("stage-limits-null", {"stage_limits": None}),
    ("api-errors-zero", {"max_api_errors": 0}),
    ("api-errors-bool", {"max_api_errors": True}),
    ("api-errors-string", {"max_api_errors": "3"}),
    ("api-errors-null", {"max_api_errors": None}),
    ("day-window-zero", {"day_window_seconds": 0}),
    ("day-window-negative", {"day_window_seconds": -86_400}),
    ("day-window-over-storage-bound", {"day_window_seconds": 2**62 + 1}),
    ("day-window-float", {"day_window_seconds": 86_400.0}),
    ("trust-env-string", {"transport.trust_env": "true"}),
    ("trust-env-int", {"transport.trust_env": 1}),
    ("trust-env-null", {"transport.trust_env": None}),
    ("transport-null", {"transport": None}),
    ("transport-empty", {"transport": {}}),
    ("transport-extra-key", {"transport.proxy": "http://p"}),
    (
        "max-retries-missing",
        {"transport": {"trust_env": False, "max_retry_after_seconds": 20.0}},
    ),
    (
        "max-retry-after-missing",
        {"transport": {"trust_env": False, "max_retries": 0}},
    ),
    ("max-retries-negative", {"transport.max_retries": -1}),
    ("max-retries-float", {"transport.max_retries": 1.0}),
    ("max-retries-bool", {"transport.max_retries": True}),
    ("max-retries-string", {"transport.max_retries": "1"}),
    ("max-retries-null", {"transport.max_retries": None}),
    ("max-retry-after-zero", {"transport.max_retry_after_seconds": 0.0}),
    ("max-retry-after-negative", {"transport.max_retry_after_seconds": -1.0}),
    ("max-retry-after-bool", {"transport.max_retry_after_seconds": True}),
    ("max-retry-after-string", {"transport.max_retry_after_seconds": "20"}),
    ("max-retry-after-null", {"transport.max_retry_after_seconds": None}),
    ("max-retry-after-infinite", {"transport.max_retry_after_seconds": float("inf")}),
    ("max-retry-after-nan", {"transport.max_retry_after_seconds": float("nan")}),
    # One call and its retries must fit every cap they are reserved in.
    ("max-retries-over-job", {"transport.max_retries": 2, "max_calls_per_job": 2}),
    (
        "max-retries-over-stage",
        {"transport.max_retries": 2, "max_calls_per_job": None, "stage_limits.concept_select": 2},
    ),
    (
        "max-retries-over-window",
        {
            "transport.max_retries": 2,
            "max_calls_per_job": None,
            "window.max_window_calls": 2,
        },
    ),
    ("max-retries-over-error-stop", {"transport.max_retries": 2, "max_api_errors": 2}),
    ("decision-text", {"window.authorizing_decision": "four-seventy"}),
    ("decision-empty", {"window.authorizing_decision": ""}),
    ("decision-int", {"window.authorizing_decision": 475}),
    ("decision-too-long", {"window.authorizing_decision": "1234567"}),
    ("arm-id-short", {"window.arm_id": "ab"}),
    ("arm-id-uppercase", {"window.arm_id": "Gemini-Arm"}),
    ("arm-id-space", {"window.arm_id": "gemini arm"}),
    ("window-calls-zero", {"window.max_window_calls": 0}),
    ("window-calls-string", {"window.max_window_calls": "50"}),
    ("window-calls-bool", {"window.max_window_calls": True}),
    ("manifest-absolute", {"window.job_manifest_path": "/configs/jobs.json"}),
    ("manifest-outside-configs", {"window.job_manifest_path": "runs/jobs.json"}),
    ("manifest-traversal", {"window.job_manifest_path": "configs/../runs/jobs.json"}),
    ("manifest-directory-itself", {"window.job_manifest_path": "configs"}),
    ("manifest-drive", {"window.job_manifest_path": "configs/a:b.json"}),
    ("manifest-sha-short", {"window.job_manifest_sha256": "ab" * 31}),
    ("manifest-sha-uppercase", {"window.job_manifest_sha256": "AB" * 32}),
    ("manifest-sha-null", {"window.job_manifest_sha256": None}),
    ("zone-space", {"usd.time_zone": "Not A Zone"}),
    ("zone-empty", {"usd.time_zone": ""}),
    ("zone-traversal", {"usd.time_zone": "../etc/passwd"}),
    ("pacing-other", {"usd.pacing": "daily"}),
    ("pacing-null", {"usd.pacing": None}),
    ("credit-bad-month", {"usd.monthly_credit_usd": {"2033-13": 1.0}}),
    ("credit-short-month", {"usd.monthly_credit_usd": {"2033-5": 1.0}}),
    ("credit-negative", {"usd.monthly_credit_usd": {"2033-05": -1.0}}),
    ("credit-bool", {"usd.monthly_credit_usd": {"2033-05": True}}),
    ("credit-string", {"usd.monthly_credit_usd": {"2033-05": "10"}}),
    ("credit-nan", {"usd.monthly_credit_usd": {"2033-05": float("nan")}}),
    ("credit-inf", {"usd.monthly_credit_usd": {"2033-05": float("inf")}}),
    ("credit-list", {"usd.monthly_credit_usd": ["2033-05"]}),
    ("prices-empty", {"usd.prices_usd_per_mtok": {}}),
    ("prices-other-model-only", {"usd.prices_usd_per_mtok": {OTHER_MODEL: OTHER_PRICE}}),
    (
        "prices-bad-model-key",
        {"usd.prices_usd_per_mtok": {MODEL: OTHER_PRICE, "claude-haiku-5-5": OTHER_PRICE}},
    ),
    (
        "price-zero-input",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 0, "cached_input": 0, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-zero-output",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 1, "cached_input": 0, "output": 0},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-negative",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": -1, "cached_input": 0, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-bool",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": True, "cached_input": 0, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-string",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": "1", "cached_input": 0, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-nan",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": float("nan"), "cached_input": 0, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-cached-above-input",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 1, "cached_input": 2, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-cached-negative",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": {"input": 1, "cached_input": -1, "output": 1},
                    "long_prompt": None,
                }
            }
        },
    ),
    (
        "price-long-prompt-zero-threshold",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    **OTHER_PRICE,
                    "long_prompt": {**OTHER_PRICE["long_prompt"], "over_prompt_tokens": 0},
                }
            }
        },
    ),
    (
        "price-long-prompt-no-threshold",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    "standard": OTHER_PRICE["standard"],
                    "long_prompt": {"input": 4.0, "cached_input": 2.0, "output": 6.0},
                }
            }
        },
    ),
    (
        "price-long-prompt-cached-above-input",
        {
            "usd.prices_usd_per_mtok": {
                MODEL: {
                    **OTHER_PRICE,
                    "long_prompt": {**OTHER_PRICE["long_prompt"], "cached_input": 9.0},
                }
            }
        },
    ),
    ("ledger-driver-other", {"ledger.sqlite_driver": "apsw"}),
    ("ledger-version-empty", {"ledger.sqlite_minimum_version": ""}),
    ("ledger-path-configs", {"ledger.path": "configs/gemini.sqlite3"}),
    ("ledger-path-root-dir-only", {"ledger.path": "runs"}),
    ("ledger-path-absolute", {"ledger.path": "/runs/g.sqlite3"}),
    ("ledger-path-traversal", {"ledger.path": "runs/../g.sqlite3"}),
    ("ledger-path-drive", {"ledger.path": "runs/c:g.sqlite3"}),
    ("ledger-path-empty", {"ledger.path": ""}),
    ("ledger-busy-zero", {"ledger.busy_timeout_ms": 0}),
    ("ledger-busy-float", {"ledger.busy_timeout_ms": 1.5}),
    ("ledger-busy-bool", {"ledger.busy_timeout_ms": True}),
]


@pytest.mark.parametrize(("name", "changes"), REFUSALS, ids=[row[0] for row in REFUSALS])
def test_an_invalid_profile_value_is_refused(name: str, changes: dict[str, Any]) -> None:
    del name
    with pytest.raises(ValidationError):
        build(**changes)


@pytest.mark.parametrize(
    "image_changes",
    [
        {"max_images_per_call": 0},
        {"max_images_per_call": True},
        {"max_images_per_call": "3"},
        {"image_tokens_upper": 0},
        {"image_tokens_upper": 2.5},
        {"image_transfer": {**IMAGES["image_transfer"], "min_edge_px": 4096}},
        {"image_transfer": {**IMAGES["image_transfer"], "max_aspect_error": 1.0}},
        {"image_transfer": {"max_edge_px": 1024}},
        {"image_transfer": None},
    ],
)
def test_an_invalid_images_value_is_refused(image_changes: dict[str, Any]) -> None:
    raw = with_images()
    raw["images"].update(image_changes)

    with pytest.raises(ValidationError):
        GeminiVlmSettings.model_validate(raw)


def test_the_refusal_table_names_every_profile_field() -> None:
    # A new field without a refusal row would be unprotected: every top-level key has a row.
    named = {changes_key.split(".")[0] for _, changes in REFUSALS for changes_key in changes}
    named |= {"images"}
    assert set(raw_settings()).issubset(named)


def test_the_override_table_names_every_leaf_but_the_nested_price_tiers() -> None:
    covered = {
        key.split(".")[0] + "." + key.split(".")[1] if "." in key else key
        for _, c, _, _ in OVERRIDES
        for key in c
    }
    top = {key.split(".")[0] for key in covered}
    assert set(raw_settings()) - {"images", "send_images", "data_boundary"} <= top


def test_the_stage_vocabulary_is_exactly_the_adopted_stages() -> None:
    assert GEMINI_VLM_STAGES == (
        "concept_select",
        "edit_planner",
        "edit_verifier",
        "audit",
        "count",
        "prompt_enhancement",
        "reference_judge",
        "reference_verify",
        "model_memory",
        "sam_concept",
        "reader",
        "edit_concept_select",
        "generation_verifier",
        "mark_inventory",
    )
    settings = build()
    assert settings.stage_limit("concept_select") == 20
    with pytest.raises(GeminiVlmError):
        settings.stage_limit("edit_concept_select")
    with pytest.raises(GeminiVlmError):
        settings.stage_limit("verification")
    with pytest.raises(GeminiVlmError):
        settings.stage_limit("")


@given(
    job=st.one_of(st.none(), st.integers(1, 40)),
    day=st.one_of(st.none(), st.integers(1, 40)),
    key_day=st.one_of(st.none(), st.integers(1, 40)),
    stage=st.one_of(st.none(), st.integers(1, 40)),
)
def test_property_the_caps_nest_exactly_as_none_is_the_largest(
    job: int | None, day: int | None, key_day: int | None, stage: int | None
) -> None:
    def rank(value: int | None) -> float:
        return float("inf") if value is None else value

    nested = rank(job) <= rank(day) <= rank(key_day) and rank(stage) <= rank(day)
    changes = {
        "max_calls_per_job": job,
        "max_calls_per_day": day,
        "max_calls_per_key_per_day": key_day,
        "stage_limits": {"concept_select": stage},
    }
    try:
        build(**changes)
    except ValidationError:
        assert not nested
    else:
        assert nested


# ----------------------------------------------------------------------------- the YAML words


def test_the_loader_reads_every_unlimited_word_of_the_new_cap_keys_as_no_limit() -> None:
    for word in [*sorted(UNLIMITED_WORDS), "None", "NULL"]:
        text = (
            "gemini_vlm:\n  max_calls_per_job: "
            + word
            + "\n  stage_limits:\n    concept_select: "
            + word
            + "\n  window:\n    max_window_calls: "
            + word
            + "\n"
        )
        loaded = yaml.load(text, Loader=UniqueKeySafeLoader)["gemini_vlm"]
        assert loaded["max_calls_per_job"] is None
        assert loaded["stage_limits"] == {"concept_select": None}
        assert loaded["window"]["max_window_calls"] is None


@pytest.mark.parametrize("empty", ["", "~"])
def test_the_loader_refuses_an_empty_or_tilde_value_for_every_gemini_cap(empty: str) -> None:
    assert "stage_limits" in CALL_LIMIT_MAPPING_KEYS
    for key in (
        "max_calls_per_job",
        "max_calls_per_day",
        "max_calls_per_key_per_day",
        "max_window_calls",
    ):
        assert key in CALL_LIMIT_KEYS
        with pytest.raises(yaml.YAMLError, match="empty or ~"):
            yaml.load(f"gemini_vlm:\n  {key}: {empty}\n", Loader=UniqueKeySafeLoader)
    with pytest.raises(yaml.YAMLError, match="empty or ~"):
        yaml.load(
            f"gemini_vlm:\n  stage_limits:\n    concept_select: {empty}\n",
            Loader=UniqueKeySafeLoader,
        )


# ----------------------------------------------------------------------------- the example overlay


def example() -> dict[str, Any]:
    return yaml.load(OVERLAY.read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader)


def test_the_example_overlay_is_a_fragment_that_validates_as_a_block() -> None:
    raw = example()

    assert "schema_version" not in raw and "profile" not in raw
    assert set(raw) == {"policy", "gemini", "gemini_vlm"}
    settings = GeminiVlmSettings.model_validate(raw["gemini_vlm"])
    assert settings.enabled and settings.model == MODEL and not settings.send_images
    assert settings.window.authorizing_decision == "475"
    assert "decisions 450, 456, 457, 475" in OVERLAY.read_text(encoding="utf-8")


def test_the_example_overlay_names_every_field_of_the_block() -> None:
    block = example()["gemini_vlm"]

    # ``edit_planner`` belongs to one stage only (decision 526): the route-A example omits it and
    # the edit example (test_gemini_edit_profiles) declares it.
    assert set(block) == set(GeminiVlmSettings.model_fields) - GeminiVlmSettings.stage_only_fields
    assert set(block["window"]) == set(raw_settings()["window"])
    assert set(block["usd"]) == set(raw_settings()["usd"])
    assert set(block["ledger"]) == set(raw_settings()["ledger"])


# ----------------------------------------------------------------------------- runtime cross-checks


def committed(name: str = "dev") -> dict[str, Any]:
    return yaml.load(
        (ROOT / f"configs/{name}.yaml").read_text(encoding="utf-8"), Loader=UniqueKeySafeLoader
    )


def runtime(**changes: Any) -> dict[str, Any]:
    """A committed profile with the cloud policy on and the Gemini VLM block declared."""

    raw = committed()
    raw["policy"]["allow_cloud"] = True
    raw["gemini_vlm"] = with_changes(changes)
    return raw


def test_the_block_loads_into_the_runtime_settings_beside_the_committed_profile() -> None:
    settings = RuntimeSettings.model_validate(runtime())

    assert settings.gemini_vlm is not None and settings.gemini_vlm.enabled
    assert settings.model_dump(mode="json")["gemini_vlm"]["model"] == MODEL


@pytest.mark.parametrize("name", ["dev", "linux-h200"])
def test_no_committed_profile_declares_gemini_vlm_so_it_is_off(name: str) -> None:
    raw = committed(name)

    assert "gemini_vlm" not in raw
    settings = RuntimeSettings.model_validate(raw)
    assert settings.gemini_vlm is None
    assert "gemini_vlm" not in settings.model_dump(mode="json")


def test_a_disabled_block_needs_no_cloud_policy_but_is_still_checked_for_model_and_images() -> None:
    raw = committed()
    raw["gemini_vlm"] = with_changes({"enabled": False})
    assert RuntimeSettings.model_validate(raw).gemini_vlm is not None

    raw["gemini_vlm"] = with_changes(
        {
            "enabled": False,
            "model": OTHER_MODEL,
            "usd.prices_usd_per_mtok": {OTHER_MODEL: OTHER_PRICE},
        }
    )
    with pytest.raises(ValidationError, match=r"gemini_vlm\.model"):
        RuntimeSettings.model_validate(raw)


def test_gemini_vlm_boundary_refusals() -> None:
    """RuntimeSettings.validate_gemini_vlm_boundary refuses each unsafe or unreviewed block."""

    def refused(raw: dict[str, Any], message: str) -> None:
        with pytest.raises(ValidationError, match=message):
            RuntimeSettings.model_validate(raw)

    # The cloud policy is a separate switch from the block.
    off = runtime()
    off["policy"]["allow_cloud"] = False
    refused(off, "requires policy.allow_cloud")

    # The model must be approved in the shared Gemini block, whatever the price table says.
    unapproved = runtime(
        model="gemini-3.9-unlisted",
        **{"usd.prices_usd_per_mtok": {"gemini-3.9-unlisted": OTHER_PRICE}},
    )
    refused(unapproved, "gemini_vlm.model")

    absent = runtime()
    absent.pop("gemini")
    refused(absent, "approved_models is required")

    # An image-generation model is reviewed as an image model, never as a text VLM.
    image_model = runtime(
        model=OTHER_MODEL, **{"usd.prices_usd_per_mtok": {OTHER_MODEL: OTHER_PRICE}}
    )
    refused(image_model, "gemini_vlm.model")

    # The retired spelling is not a reviewed model whatever the price table and approval say.
    retired = runtime(
        model="gemini-api", **{"usd.prices_usd_per_mtok": {"gemini-api": OTHER_PRICE}}
    )
    retired["gemini"]["approved_models"].append("gemini-api")
    refused(retired, "gemini_vlm.model|gemini-api")

    # Images beyond the reviewed capacity of the model.
    images = copy.deepcopy(IMAGES)
    images["max_images_per_call"] = 3601
    too_many = runtime(send_images=True, images=images)
    refused(too_many, "exceeds the reviewed image capacity")

    # Loopback test security never mixes with a paid third-party call.
    loopback = runtime()
    loopback["loopback_test_security"] = {}
    with pytest.raises(ValidationError):
        RuntimeSettings.model_validate(loopback)

    # The ledger is the provider's own: no other family's file may be reused.
    shared = runtime()
    shared["claude"]["ledger"]["path"] = shared["gemini_vlm"]["ledger"]["path"]
    refused(shared, "needs its own durable call ledger")


@pytest.mark.parametrize(
    "path",
    [
        "runs/gemini-vlm/call-ledger.sqlite3",
        "runs/Gemini-VLM/Call-Ledger.sqlite3",
        "runs/gemini-vlm/./call-ledger.sqlite3",
        "runs\\gemini-vlm\\call-ledger.sqlite3",
    ],
)
def test_the_ledger_path_spellings_of_another_ledger_are_the_same_file(path: str) -> None:
    raw = runtime(**{"ledger.path": "runs/gemini-vlm/call-ledger.sqlite3"})
    raw["claude"]["ledger"]["path"] = path

    with pytest.raises(ValidationError, match="own durable call ledger"):
        RuntimeSettings.model_validate(raw)


def test_a_distinct_ledger_path_is_accepted_beside_the_claude_one() -> None:
    raw = runtime()

    assert raw["claude"]["ledger"]["path"] != raw["gemini_vlm"]["ledger"]["path"]
    RuntimeSettings.model_validate(raw)


def test_the_block_takes_the_state_of_the_reviewed_image_capacity_not_a_source_constant() -> None:
    images = copy.deepcopy(IMAGES)
    images["max_images_per_call"] = 3600

    settings = RuntimeSettings.model_validate(runtime(send_images=True, images=images))

    assert settings.gemini_vlm is not None and settings.gemini_vlm.images is not None
    assert settings.gemini_vlm.images.max_images_per_call == 3600
