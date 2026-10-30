"""R3-FEATURES-E2c: the optional ``text_verification`` profile block (decisions 346, 347, 348).

Every field has an override test and a refusal test. The block is optional: absent means text
checking is not configured, and an absent block leaves every serialized profile (and so every
digest bound to one) exactly as it was. The reader key files are credential roles of their own.
CPU only: no key is read, no socket opened, no file besides the committed profiles and the example
overlay.

Invariant under test: a profile loads only if its quorum is between 1 and the number of readers
(or there are no readers and text checking is off), its readers are distinct by id and endpoint,
and every reader meets the DINO-client endpoint, key and timeout rules; any other state is refused.
"""

from __future__ import annotations

import copy
from typing import Any, get_args

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import (
    STANDALONE_OPTIONAL_SECTIONS,
    RuntimeSettings,
    TextReaderSettings,
    TextVerificationSettings,
    load_runtime_settings,
    resolve_runtime_settings,
)
from image_correction.text_check import TEXT_CHECK_MODES
from tests.config_factories import text_reader_payload, text_verification_payload
from tests.support.network_guard import no_network  # noqa: F401
from tests.unit.claude_fixtures import ROOT

pytestmark = pytest.mark.usefixtures("no_network")

OVERLAY = ROOT / "configs/overlays/text-verification.example.yaml"
COMMITTED = ("configs/dev.yaml", "configs/linux-h200.yaml")
BLOCK_KEYS = (
    "default_mode",
    "min_agreeing_readers",
    "readers",
    "max_expected_texts",
    "max_expected_text_characters",
)
EXPECTED_TEXT_LIMITS = ("max_expected_texts", "max_expected_text_characters")


def build(**changes: Any) -> TextVerificationSettings:
    return TextVerificationSettings.model_validate(text_verification_payload(**changes))


def profile(name: str = "configs/dev.yaml") -> dict[str, Any]:
    return yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))


def with_block(block: dict[str, Any] | None, name: str = "configs/dev.yaml") -> dict[str, Any]:
    raw = profile(name)
    raw["text_verification"] = block
    return raw


# the whole block


def test_the_test_block_validates() -> None:
    settings = build()

    assert settings.default_mode == "lenient" and settings.min_agreeing_readers == 2
    assert [reader.reader_id for reader in settings.readers] == ["surya", "paddleocr_vl"]
    assert settings.readers[0].base_url == "http://127.0.0.1:8095"


def test_the_example_overlay_validates_on_each_committed_profile() -> None:
    overlay = yaml.safe_load(OVERLAY.read_text(encoding="utf-8"))

    assert set(overlay) == {"text_verification"}
    for name in COMMITTED:
        raw = profile(name)
        raw.update(copy.deepcopy(overlay))
        block = RuntimeSettings.model_validate(raw).text_verification
        assert block is not None
        assert block.default_mode == "lenient" and block.min_agreeing_readers == 2
        assert [reader.reader_id for reader in block.readers] == ["surya", "paddleocr_vl"]
        assert (block.max_expected_texts, block.max_expected_text_characters) == (8, 200)
        assert all(reader.dispatch.idempotent for reader in block.readers)


# absent means not configured


@pytest.mark.parametrize("name", COMMITTED)
def test_no_committed_profile_declares_the_block(name: str) -> None:
    assert "text_verification" not in profile(name)
    assert RuntimeSettings.model_validate(profile(name)).text_verification is None


@pytest.mark.parametrize("name", COMMITTED)
def test_an_absent_block_leaves_the_serialized_profile_unchanged(name: str) -> None:
    # The profile digests hash the dump; a key that appeared as null would move every digest.
    absent = RuntimeSettings.model_validate(profile(name))
    explicit_null = RuntimeSettings.model_validate(with_block(None, name))

    for settings in (absent, explicit_null):
        assert "text_verification" not in settings.model_dump()
        assert "text_verification" not in settings.model_dump(mode="json")
        assert "text_verification" not in settings.model_dump_json()
    assert absent.model_dump_json() == explicit_null.model_dump_json()


def test_a_declared_block_is_in_the_dump_and_a_changed_reader_list_changes_it() -> None:
    # Pre-mortem row 18: the profile identity must follow the reader list.
    one = RuntimeSettings.model_validate(
        with_block(text_verification_payload(min_agreeing_readers=1))
    )
    two = RuntimeSettings.model_validate(with_block(text_verification_payload()))
    swapped = RuntimeSettings.model_validate(
        with_block(
            text_verification_payload(
                readers=[text_reader_payload("paddleocr_vl"), text_reader_payload("surya")]
            )
        )
    )
    bare = RuntimeSettings.model_validate(profile())

    dumps = {item.model_dump_json() for item in (one, two, swapped, bare)}
    assert len(dumps) == 4
    assert "text_verification" in two.model_dump(mode="json")


# the top level


def test_the_mode_vocabulary_of_the_profile_is_the_judges() -> None:
    annotation = TextVerificationSettings.model_fields["default_mode"].annotation

    assert set(get_args(annotation)) == TEXT_CHECK_MODES


@pytest.mark.parametrize("mode", ["lenient", "strict", "off"])
def test_default_mode_override(mode: str) -> None:
    assert build(default_mode=mode).default_mode == mode


@pytest.mark.parametrize("mode", ["Lenient", "loose", "", None, 1, True])
def test_default_mode_refusal(mode: object) -> None:
    with pytest.raises(ValidationError):
        build(default_mode=mode)


@pytest.mark.parametrize("quorum", [1, 2])
def test_min_agreeing_readers_override(quorum: int) -> None:
    assert build(min_agreeing_readers=quorum).min_agreeing_readers == quorum


@pytest.mark.parametrize("quorum", [0, -1, 3, 100, True, 1.0, "2", None])
def test_min_agreeing_readers_refusal_with_two_readers(quorum: object) -> None:
    with pytest.raises(ValidationError):
        build(min_agreeing_readers=quorum)


def test_the_quorum_error_names_the_reader_count() -> None:
    with pytest.raises(ValidationError, match="exceeds the number of configured readers"):
        build(min_agreeing_readers=3)


@pytest.mark.parametrize("key", EXPECTED_TEXT_LIMITS)
@pytest.mark.parametrize("value", [1, 2, 64, 4096])
def test_expected_text_limit_override(key: str, value: int) -> None:
    assert getattr(build(**{key: value}), key) == value


@pytest.mark.parametrize("key", EXPECTED_TEXT_LIMITS)
@pytest.mark.parametrize("value", [0, -1, True, 1.0, "8", None, [8]])
def test_expected_text_limit_refusal(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        build(**{key: value})


@pytest.mark.parametrize("key", EXPECTED_TEXT_LIMITS)
def test_expected_text_limits_are_required_without_readers_too(key: str) -> None:
    payload = text_verification_payload(default_mode="off", min_agreeing_readers=None, readers=[])
    del payload[key]

    with pytest.raises(ValidationError, match="every setting explicitly"):
        TextVerificationSettings.model_validate(payload)


@pytest.mark.parametrize("key", EXPECTED_TEXT_LIMITS)
def test_a_changed_expected_text_limit_changes_the_profile_dump(key: str) -> None:
    # The limits decide whether a text result is "unverified", so the profile identity follows.
    base = RuntimeSettings.model_validate(with_block(text_verification_payload()))
    changed = RuntimeSettings.model_validate(with_block(text_verification_payload(**{key: 9})))

    assert base.model_dump_json() != changed.model_dump_json()


@pytest.mark.parametrize("key", BLOCK_KEYS)
def test_every_block_key_is_required(key: str) -> None:
    payload = text_verification_payload()
    del payload[key]

    with pytest.raises(ValidationError, match="every setting explicitly"):
        TextVerificationSettings.model_validate(payload)


def test_an_unknown_block_key_is_refused() -> None:
    with pytest.raises(ValidationError):
        build(extra_setting=1)


def test_a_reader_less_block_is_off_with_a_null_quorum() -> None:
    settings = build(default_mode="off", min_agreeing_readers=None, readers=[])

    assert settings.readers == () and settings.default_mode == "off"


@pytest.mark.parametrize(
    ("mode", "quorum"), [("lenient", None), ("strict", None), ("off", 1), ("lenient", 1)]
)
def test_a_reader_less_block_refuses_checking_or_a_quorum(mode: str, quorum: int | None) -> None:
    with pytest.raises(ValidationError, match="without readers"):
        build(default_mode=mode, min_agreeing_readers=quorum, readers=[])


def test_readers_require_a_quorum() -> None:
    with pytest.raises(ValidationError, match="requires min_agreeing_readers"):
        build(min_agreeing_readers=None)


@given(count=st.integers(1, 4), quorum=st.integers(-1, 6))
def test_the_quorum_is_valid_exactly_between_one_and_the_reader_count(
    count: int, quorum: int
) -> None:
    readers = [
        text_reader_payload(f"reader_{index}", base_url=f"http://127.0.0.1:{9000 + index}")
        for index in range(count)
    ]
    payload = text_verification_payload(readers=readers, min_agreeing_readers=quorum)

    if 1 <= quorum <= count:
        assert TextVerificationSettings.model_validate(payload).min_agreeing_readers == quorum
    else:
        with pytest.raises(ValidationError):
            TextVerificationSettings.model_validate(payload)


# readers


def test_reader_ids_must_be_distinct() -> None:
    twin = text_reader_payload("surya", base_url="http://127.0.0.1:8099")

    with pytest.raises(ValidationError, match="reader_id values must be distinct"):
        build(readers=[text_reader_payload("surya"), twin])


def test_readers_must_not_share_an_endpoint() -> None:
    same = text_reader_payload("paddleocr_vl", base_url="http://127.0.0.1:8095")

    with pytest.raises(ValidationError, match="must not share an endpoint"):
        build(readers=[text_reader_payload("surya"), same])


def test_a_reader_may_list_several_replicas() -> None:
    reader = text_reader_payload("surya")
    reader["endpoints"] = [{"url": "http://127.0.0.1:8095"}, {"url": "http://127.0.0.1:8195"}]
    reader["dispatch"] = {
        **reader["dispatch"],  # type: ignore[dict-item]
        "readings": "service_signals",
        "max_endpoint_attempts": 2,
    }

    settings = build(readers=[reader], min_agreeing_readers=1)

    assert len(settings.readers[0].endpoints) == 2


def test_several_replicas_need_service_signals() -> None:
    reader = text_reader_payload("surya")
    reader["endpoints"] = [{"url": "http://127.0.0.1:8095"}, {"url": "http://127.0.0.1:8195"}]

    with pytest.raises(ValidationError, match="service_signals"):
        build(readers=[reader], min_agreeing_readers=1)


@pytest.mark.parametrize("reader_id", ["vlm", "surya", "paddleocr_vl", "cloud_reader_2", "ab"])
def test_reader_id_override(reader_id: str) -> None:
    reader = TextReaderSettings.model_validate(text_reader_payload(reader_id))

    assert reader.reader_id == reader_id


@pytest.mark.parametrize(
    "reader_id", ["", "s", "Surya", "1surya", "_surya", "sur ya", "sur-ya", "a" * 65, "süryä", None]
)
def test_reader_id_refusal(reader_id: object) -> None:
    payload = text_reader_payload("surya")
    payload["reader_id"] = reader_id

    with pytest.raises(ValidationError):
        TextReaderSettings.model_validate(payload)


def test_a_reader_id_is_required() -> None:
    payload = text_reader_payload("surya")
    del payload["reader_id"]

    with pytest.raises(ValidationError, match="every setting explicitly"):
        TextReaderSettings.model_validate(payload)


@pytest.mark.parametrize(
    "key",
    [
        "endpoints",
        "dispatch",
        "allow_remote_endpoint",
        "api_key_file",
        "tls_ca_bundle_file",
        "model",
        "connect_timeout_seconds",
        "read_timeout_seconds",
        "total_deadline_seconds",
        "retry_backoff_seconds",
        "max_response_bytes",
    ],
)
def test_every_reader_key_is_required(key: str) -> None:
    payload = text_reader_payload("surya")
    del payload[key]

    with pytest.raises(ValidationError):
        TextReaderSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("model", "other-served-model"),
        ("connect_timeout_seconds", 5.0),
        ("read_timeout_seconds", 120.0),
        ("total_deadline_seconds", 300.0),
        ("retry_backoff_seconds", 0.0),
        ("max_response_bytes", 8_388_608),
        ("api_key_file", ".secrets/another-reader.key"),
        ("max_attempts", 3),
    ],
)
def test_reader_override(key: str, value: object) -> None:
    reader = TextReaderSettings.model_validate(text_reader_payload("surya", **{key: value}))

    if key == "max_attempts":
        assert reader.dispatch.max_endpoint_attempts == value
    else:
        assert getattr(reader, key) == value


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("model", ""),
        ("connect_timeout_seconds", 0.0),
        ("read_timeout_seconds", -1.0),
        ("total_deadline_seconds", float("inf")),
        ("retry_backoff_seconds", -0.5),
        ("max_response_bytes", 10),
        ("api_key_file", "keys/ocr.key"),
        ("api_key_file", ".secrets/nested/ocr.key"),
        ("api_key_file", "../.secrets/ocr.key"),
        ("base_url", "http://ocr.example.org:8095"),
        ("base_url", "http://localhost:8095"),
        ("tls_ca_bundle_file", "../outside.pem"),
    ],
)
def test_reader_refusal(key: str, value: object) -> None:
    with pytest.raises(ValidationError):
        TextReaderSettings.model_validate(text_reader_payload("surya", **{key: value}))


def test_a_remote_reader_needs_https_and_the_explicit_approval() -> None:
    remote = {"base_url": "https://ocr.example.org:9443", "allow_remote_endpoint": True}

    reader = TextReaderSettings.model_validate(text_reader_payload("surya", **remote))

    assert reader.base_url == "https://ocr.example.org:9443"
    with pytest.raises(ValidationError):
        TextReaderSettings.model_validate(
            text_reader_payload("surya", base_url="https://ocr.example.org:9443")
        )


def test_the_deadline_must_cover_the_retries() -> None:
    with pytest.raises(ValidationError, match="deadline cannot cover its retries"):
        TextReaderSettings.model_validate(
            text_reader_payload(
                "surya", max_attempts=5, total_deadline_seconds=1.0, retry_backoff_seconds=1.0
            )
        )


def test_the_reader_label_names_the_text_reader() -> None:
    with pytest.raises(ValidationError, match="text reader client"):
        TextReaderSettings.model_validate(text_reader_payload("surya", base_url="ftp://x"))


# credentials


def test_each_reader_key_is_registered_as_its_own_credential() -> None:
    raw = with_block(text_verification_payload())
    settings = RuntimeSettings.model_validate(raw)

    resolved = resolve_runtime_settings(settings, ROOT)

    assert resolved.credential_paths["text_reader:surya"].name == "ocr-surya-test.key"
    assert resolved.credential_paths["text_reader:paddleocr_vl"].name == "ocr-paddleocr_vl-test.key"
    assert resolved.credential_paths["text_reader:surya"].parent.name == ".secrets"


def test_no_block_registers_no_reader_credential() -> None:
    resolved = load_runtime_settings("configs/dev.yaml", ROOT)

    assert not [name for name in resolved.credential_paths if name.startswith("text_reader:")]


def test_the_reader_key_files_are_bound_to_their_listeners() -> None:
    settings = RuntimeSettings.model_validate(with_block(text_verification_payload()))

    bindings = dict(settings.key_file_bindings())

    surya = bindings[".secrets/ocr-surya-test.key"]
    paddle = bindings[".secrets/ocr-paddleocr_vl-test.key"]
    assert surya[0] == paddle[0] == "outbound" and surya != paddle


def test_two_readers_never_share_a_key_file() -> None:
    shared = ".secrets/ocr-shared.key"
    block = text_verification_payload(
        readers=[
            text_reader_payload("surya", api_key_file=shared),
            text_reader_payload("paddleocr_vl", api_key_file=shared),
        ]
    )

    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(with_block(block))


@pytest.mark.parametrize(
    "other_key",
    [
        "./.secrets/claude.api-key",
        "./.secrets/gemini.api-key",
        "./.secrets/embedding-service.api-key",
    ],
)
def test_a_reader_key_may_not_be_another_roles_key(other_key: str) -> None:
    block = text_verification_payload()
    block["readers"][0]["api_key_file"] = other_key  # type: ignore[index]

    with pytest.raises(ValidationError, match="must not be shared"):
        RuntimeSettings.model_validate(with_block(block))


def test_a_standalone_correction_profile_may_carry_the_block() -> None:
    assert "text_verification" in STANDALONE_OPTIONAL_SECTIONS["correction"]
