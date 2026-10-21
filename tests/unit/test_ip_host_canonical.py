"""The canonical IP host spelling is ours, not the interpreter's (R3-CI-IPV6-CANON).

CPython 3.12.11 (gh-87799) renders an IPv4-mapped IPv6 address in dotted form through ``str``;
earlier releases render hex. Every test that depends on the spelling runs under both
renderings, the native one and a patched dotted one.
"""

from __future__ import annotations

import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import wp8_evaluation
from image_correction.config import (
    OcrVlmSettings,
    canonical_ip_host,
    canonical_service_endpoint,
    validate_knowledge_client_url,
)
from image_correction.qwen_client import endpoint_is_loopback, validate_base_url
from tests.unit.test_config_effect_gates import OCR_VLM, _section

RENDERINGS = ("native", "dotted")
_ORIGINAL_STR = ipaddress.IPv6Address.__str__


def _dotted_str(self: ipaddress.IPv6Address) -> str:
    mapped = self.ipv4_mapped
    return _ORIGINAL_STR(self) if mapped is None else f"::ffff:{mapped}"


@contextmanager
def rendering(kind: str) -> Iterator[None]:
    """Run with the interpreter's own ``str`` or with the post-3.12.11 dotted mapped form."""

    if kind == "native":
        yield
        return
    with mock.patch.object(ipaddress.IPv6Address, "__str__", _dotted_str):
        yield


def test_the_dotted_rendering_patch_reproduces_the_newer_interpreter() -> None:
    address = ipaddress.IPv6Address("::ffff:7f00:1")
    with rendering("dotted"):
        assert address.compressed == "::ffff:127.0.0.1"
    assert address.compressed in {"::ffff:7f00:1", "::ffff:127.0.0.1"}


@pytest.mark.parametrize(
    ("literal", "expected"),
    [
        ("127.0.0.1", "127.0.0.1"),
        ("::1", "::1"),
        ("::", "::"),
        ("::ffff:127.0.0.1", "::ffff:7f00:1"),
        ("::ffff:7f00:1", "::ffff:7f00:1"),
        ("2001:DB8:0:0:1:0:0:1", "2001:db8::1:0:0:1"),
        ("2001:db8:0:0:0:1:0:0", "2001:db8::1:0:0"),
        ("1:0:2:0:3:0:4:0", "1:0:2:0:3:0:4:0"),
        ("0:0:0:0:0:0:0:1", "::1"),
        ("fe80::1%eth0", "fe80::1%eth0"),
        ("1::", "1::"),
    ],
)
@pytest.mark.parametrize("kind", RENDERINGS)
def test_canonical_ip_host_table(literal: str, expected: str, kind: str) -> None:
    with rendering(kind):
        assert canonical_ip_host(ipaddress.ip_address(literal)) == expected


@pytest.mark.parametrize("kind", RENDERINGS)
@pytest.mark.parametrize("spelling", ["::ffff:7f00:1", "::ffff:127.0.0.1", "::FFFF:7F00:0001"])
def test_a_mapped_loopback_spelling_normalizes_to_one_hex_origin(spelling: str, kind: str) -> None:
    with rendering(kind):
        url = f"https://[{spelling}]:8000"
        assert (
            validate_knowledge_client_url(url, allow_remote_endpoint=True, label="X")
            == "https://[::ffff:7f00:1]:8000"
        )
        assert (
            validate_base_url(f"{url}/v1", allow_remote_endpoint=True)
            == "https://[::ffff:7f00:1]:8000/v1"
        )
        assert wp8_evaluation._dependency_origin(url) == "https://[::ffff:7f00:1]:8000"
        assert not endpoint_is_loopback(url)


@pytest.mark.parametrize("kind", RENDERINGS)
def test_service_identity_does_not_depend_on_the_rendering(kind: str) -> None:
    with rendering(kind):
        assert canonical_service_endpoint("https://[2001:DB8:0:0:1:0:0:1]:8000/") == (
            "2001:db8::1:0:0:1",
            8000,
            "",
        )
        assert canonical_service_endpoint("http://[::ffff:127.0.0.1]:8000")[0] == "loopback"
        assert canonical_service_endpoint("http://[::ffff:10.0.0.1]:8000")[0] == "10.0.0.1"


@pytest.mark.parametrize("kind", RENDERINGS)
def test_a_dotted_mapped_base_url_is_not_canonical(kind: str) -> None:
    with rendering(kind):
        url = "https://[::ffff:127.0.0.1]:8000"
        assert validate_knowledge_client_url(url, allow_remote_endpoint=True) != url


@pytest.mark.parametrize("kind", RENDERINGS)
def test_the_ocr_vlm_key_exemption_is_for_a_canonical_loopback_literal_only_in_any_rendering(
    project_root: Path, kind: str
) -> None:
    """A mapped IPv4 loopback is never loopback, so it needs the receiver's key either way."""

    base = _section(project_root, OCR_VLM, "ocr.vlm").model_dump(mode="python")
    mapped = base | {
        "base_url": "https://[::ffff:7f00:1]:8000",
        "allow_remote_endpoint": True,
        "tls_ca_bundle_file": None,
    }
    with rendering(kind):
        with pytest.raises(ValidationError, match="requires its service key file"):
            OcrVlmSettings.model_validate(mapped | {"api_key_file": None})
        OcrVlmSettings.model_validate(mapped | {"api_key_file": ".secrets/ocr-vlm.key"})
        dotted = mapped | {"base_url": "https://[::ffff:127.0.0.1]:8000"}
        with pytest.raises(ValidationError, match="canonical form"):
            OcrVlmSettings.model_validate(dotted | {"api_key_file": ".secrets/ocr-vlm.key"})


_GROUP = st.one_of(st.just(0), st.just(1), st.just(0xFFFF), st.integers(0, 0xFFFF))


@st.composite
def _ipv6(draw: st.DrawFn) -> ipaddress.IPv6Address:
    groups = draw(st.lists(_GROUP, min_size=8, max_size=8))
    if draw(st.booleans()):
        groups[:6] = [0, 0, 0, 0, 0, 0xFFFF]  # an IPv4-mapped address
    return ipaddress.IPv6Address(int("".join(f"{group:04x}" for group in groups), 16))


def _spellings(address: ipaddress.IPv6Address) -> list[str]:
    groups = [(int(address) >> shift) & 0xFFFF for shift in range(112, -16, -16)]
    full = ":".join(f"{group:04x}" for group in groups)
    spellings = [full, full.upper(), ":".join(f"{group:x}" for group in groups), str(address)]
    if address.ipv4_mapped is not None:
        spellings.append(f"::ffff:{address.ipv4_mapped}")
        spellings.append(f"0:0:0:0:0:ffff:{address.ipv4_mapped}")
    return spellings


@settings(max_examples=150, deadline=None)
@given(address=_ipv6(), kind=st.sampled_from(RENDERINGS))
def test_property_normalization_is_idempotent_and_spelling_invariant(
    address: ipaddress.IPv6Address, kind: str
) -> None:
    with rendering(kind):
        canonical = canonical_ip_host(address)
        assert ipaddress.IPv6Address(canonical) == address
        assert canonical == canonical.lower()
        assert "." not in canonical
        origins = set()
        for spelling in _spellings(address):
            url = f"https://[{spelling}]:8000"
            once = validate_knowledge_client_url(url, allow_remote_endpoint=True, label="X")
            assert (
                validate_knowledge_client_url(once, allow_remote_endpoint=True, label="X") == once
            )
            origins.add(once)
        assert origins == {f"https://[{canonical}]:8000"}
        assert not endpoint_is_loopback(f"https://[{canonical}]:8000") or (
            address.ipv4_mapped is None and address.is_loopback
        )


@settings(max_examples=100, deadline=None)
@given(octets=st.lists(st.integers(0, 255), min_size=4, max_size=4))
def test_property_an_ipv4_literal_is_unchanged(octets: list[int]) -> None:
    text = ".".join(map(str, octets))
    assert canonical_ip_host(ipaddress.IPv4Address(text)) == text
