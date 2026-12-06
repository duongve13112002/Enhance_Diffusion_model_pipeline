"""R3-EMBED-LOOPBACK (decisions 426, 364(3), 265, 315, 424; R-254, R-255, R-258).

Fail-closed invariant: an external ``knowledge.embedding`` loads without
``allow_remote_endpoint`` only when every endpoint host is a literal canonical loopback IP
address. Supported remote endpoints require explicit approval and HTTPS. Service keys are
required for both. IPv4-mapped and scoped IPv6 endpoint literals are refused.
"""

from __future__ import annotations

import copy
import ipaddress
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from image_correction.config import (
    KnowledgeEmbeddingSettings,
    RuntimeSettings,
    load_runtime_settings,
    resolve_runtime_settings,
    validate_knowledge_client_url,
)
from image_correction.generation_http_client import (
    loopback_endpoint as generation_loopback_endpoint,
)
from image_correction.knowledge_runtime import (
    KnowledgeRuntimeConfigurationError,
    assemble_knowledge_runtime_settings,
    load_external_embedding_capability_evidence,
)
from image_correction.knowledge_server import IN_PROCESS_EMBEDDING_REFUSAL, serve_curator_service
from image_correction.qwen_client import endpoint_is_loopback, validate_base_url

ROOT = Path(__file__).resolve().parents[2]
AUTHORIZATION = "non-loopback base_url requires explicit authorization"
HTTPS_ONLY = "non-loopback base_url must use HTTPS"
UNSUPPORTED_IP_LITERAL = "knowledge embedding endpoint uses an unsupported IP literal"
ZERO_SHA = "0" * 64
CA_BUNDLE = "./tls/internal-ca.pem"
# Tracked profiles whose managed knowledge embedding moved to the external loopback service.
LOOPBACK_PROFILES = (
    "configs/dev.yaml",
    "configs/linux-h200.yaml",
    "configs/evaluation/r3-gen-8gb.example.yaml",
    "configs/evaluation/r3-gen-8gb-correction.example.yaml",
)
# Tracked profiles that describe a remote HTTPS embedding service.
REMOTE_PROFILES = (
    "configs/external-knowledge.example.yaml",
    "configs/services/knowledge.example.yaml",
)


def _base_embedding() -> dict[str, Any]:
    settings_ = load_runtime_settings("configs/dev.yaml", ROOT).settings
    return copy.deepcopy(settings_.model_dump(mode="python")["knowledge"]["embedding"])


def _embedding(*urls: str, flag: bool = False, **overrides: Any) -> dict[str, Any]:
    payload = _base_embedding()
    template = dict(payload["endpoints"][0])
    payload["endpoints"] = [{**template, "url": url} for url in urls]
    payload["allow_remote_endpoint"] = flag
    # A CA bundle is valid only when every endpoint is HTTPS (and a loopback HTTPS one needs it,
    # as no public CA certifies it); a pool needs the dispatch readings that several replicas use.
    all_https = all(url.lower().startswith("https:") for url in urls)
    payload["tls_ca_bundle_file"] = CA_BUNDLE if all_https else None
    if len(urls) > 1:
        payload["dispatch"] = {**payload["dispatch"], "readings": "service_signals"}
    payload.update(overrides)
    return payload


def _port(host: str) -> str:
    return f"{host}:8093"


ALLOWED_FLAGLESS = (
    "http://127.0.0.1:8093/v1",
    "http://127.0.0.1:8093/v1/",
    "HTTP://127.0.0.1:8093/v1",
    "https://127.0.0.1:8093/v1",
    "http://127.254.254.254:8093/v1",
    "http://[::1]:8093/v1",
    "http://[0:0:0:0:0:0:0:1]:8093/v1",
    "https://[::1]:8093/v1",
)

# Ambiguous or non-loopback spellings: never flag-free, whatever the scheme.
AMBIGUOUS_HOSTS = (
    "localhost",
    "LOCALHOST",
    "localhost.",
    "ip6-localhost",
    "127.0.0.1.nip.io",
    "127.0.0.1.",
    "0.0.0.0",
    "[::]",
    "127.1",
    "2130706433",
    "0x7f.0.0.1",
    "0177.0.0.1",
    "192.0.2.7",
    "10.0.0.5",
    "[2001:db8::1]",
    "embeddings.internal.example",
)

UNSUPPORTED_IP_HOSTS = (
    "[::ffff:127.0.0.1]",
    "[::ffff:7f00:1]",
    "[0:0:0:0:0:ffff:127.0.0.1]",
    "[::1%25lo]",
    "[fe80::1%25lo]",
)


@pytest.mark.parametrize("url", ALLOWED_FLAGLESS)
@pytest.mark.parametrize("flag", [False, True])
def test_literal_loopback_loads_with_or_without_the_flag(url: str, flag: bool) -> None:
    settings_ = KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=flag))
    assert settings_.allow_remote_endpoint is flag
    assert endpoint_is_loopback(url)


@pytest.mark.parametrize("host", AMBIGUOUS_HOSTS)
def test_ambiguous_hosts_need_the_flag_and_https(host: str) -> None:
    http_url = f"http://{_port(host)}/v1"
    https_url = f"https://{_port(host)}/v1"
    assert not endpoint_is_loopback(http_url)
    for url in (http_url, https_url):
        with pytest.raises(ValueError, match=AUTHORIZATION):
            KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=False))
    with pytest.raises(ValueError, match=HTTPS_ONLY):
        KnowledgeEmbeddingSettings.model_validate(_embedding(http_url, flag=True))
    KnowledgeEmbeddingSettings.model_validate(_embedding(https_url, flag=True))


@pytest.mark.parametrize("host", UNSUPPORTED_IP_HOSTS)
@pytest.mark.parametrize("scheme", ["http", "https"])
@pytest.mark.parametrize("flag", [False, True])
def test_mapped_and_scoped_embedding_endpoint_literals_are_refused(
    host: str, scheme: str, flag: bool
) -> None:
    url = f"{scheme}://{_port(host)}/v1"
    assert not endpoint_is_loopback(url)
    with pytest.raises(ValueError, match=UNSUPPORTED_IP_LITERAL):
        KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=flag))


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1@evil.example:8093/v1",
        "http://user:secret@127.0.0.1:8093/v1",
        "http://127.0.0.1:8093@evil.example/v1",
        "http://evil.example\\@127.0.0.1:8093/v1",
        "http://127.0.0.1:8093/v1?x=1",
        "http://127.0.0.1:8093/v1#frag",
        "http://127.0.0.1:8093/v2",
        "http://127.0.0.1:8093",
        "http://127.0.0.1/v1",
        "http://127.0.0.1:0/v1",
        "http://127.0.0.1:99999/v1",
        "ftp://127.0.0.1:8093/v1",
        "file:///127.0.0.1:8093/v1",
        "http://127.0.0.1 :8093/v1",
        "http://127.0.0.1:8093/\nv1",
        "http://127.0.0.1:8093/v1\x00",
    ],
)
@pytest.mark.parametrize("flag", [False, True])
def test_malformed_or_credentialed_urls_are_refused_with_any_flag(url: str, flag: bool) -> None:
    with pytest.raises(ValueError):
        KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=flag))


@pytest.mark.parametrize("padding", ["\n", " ", "\t", " \r\n"])
@pytest.mark.parametrize("flag", [False, True])
def test_surrounding_whitespace_is_stripped_before_the_endpoint_is_judged(
    padding: str, flag: bool
) -> None:
    # Settings strip surrounding whitespace first, so the judged and stored URL is the clean one.
    settings_ = KnowledgeEmbeddingSettings.model_validate(
        _embedding(f"http://127.0.0.1:8093/v1{padding}", flag=flag)
    )
    assert [entry.url for entry in settings_.endpoints] == ["http://127.0.0.1:8093/v1"]


def test_the_service_key_stays_required_for_a_loopback_endpoint() -> None:
    for flag in (False, True):
        payload = _embedding("http://127.0.0.1:8093/v1", flag=flag, service_api_key_file=None)
        with pytest.raises(ValueError, match="requires every protocol setting"):
            KnowledgeEmbeddingSettings.model_validate(payload)


def test_a_remote_https_endpoint_needs_the_flag_and_keeps_its_key() -> None:
    url = "https://embeddings.internal.example:8443/v1"
    KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=True))
    with pytest.raises(ValueError, match=AUTHORIZATION):
        KnowledgeEmbeddingSettings.model_validate(_embedding(url, flag=False))
    with pytest.raises(ValueError, match="requires every protocol setting"):
        KnowledgeEmbeddingSettings.model_validate(
            _embedding(url, flag=True, service_api_key_file=None)
        )


@pytest.mark.parametrize(
    ("urls", "flag", "refused"),
    [
        (("http://127.0.0.1:8093/v1", "http://[::1]:8094/v1"), False, False),
        (("http://127.0.0.1:8093/v1", "https://10.0.0.5:8443/v1"), False, True),
        (("https://10.0.0.5:8443/v1", "http://127.0.0.1:8093/v1"), False, True),
        (("http://127.0.0.1:8093/v1", "http://localhost:8094/v1"), False, True),
        (("http://127.0.0.1:8093/v1", "https://10.0.0.5:8443/v1"), True, False),
        (("http://127.0.0.1:8093/v1", "http://10.0.0.5:8443/v1"), True, True),
    ],
)
def test_every_endpoint_of_a_pool_is_judged(
    urls: tuple[str, ...], flag: bool, refused: bool
) -> None:
    payload = _embedding(*urls, flag=flag)
    if refused:
        with pytest.raises(ValueError, match=r"explicit authorization|must use HTTPS"):
            KnowledgeEmbeddingSettings.model_validate(payload)
    else:
        KnowledgeEmbeddingSettings.model_validate(payload)


@pytest.mark.parametrize(
    ("url", "loopback"),
    [
        ("http://127.0.0.1:1/v1", True),
        ("http://[::1]:1/v1", True),
        ("http://[::ffff:127.0.0.1]:1/v1", False),
        ("http://[::1%25lo]:1/v1", False),
        ("http://localhost:1/v1", False),
        ("http://0.0.0.0:1/v1", False),
        ("not a url", False),
        ("", False),
        ("http://:1/v1", False),
    ],
)
def test_endpoint_is_loopback_table(url: str, loopback: bool) -> None:
    assert endpoint_is_loopback(url) is loopback


def test_validate_base_url_refuses_port_zero() -> None:
    with pytest.raises(ValueError, match="between 1 and 65535"):
        validate_base_url("http://127.0.0.1:0/v1", allow_remote_endpoint=True)


# Sibling gates that share ``endpoint_is_loopback`` (the sweep is recorded in the task file).
SIBLING_HOSTS = [
    ("127.0.0.1", True),
    ("[::1]", True),
    ("[::ffff:127.0.0.1]", False),
    ("[::ffff:7f00:1]", False),
    ("[::1%25lo]", False),
    ("localhost", False),
    ("10.0.0.5", False),
]


@pytest.mark.parametrize(("host", "loopback"), SIBLING_HOSTS)
def test_the_knowledge_client_url_is_flagless_only_for_a_canonical_loopback(
    host: str, loopback: bool
) -> None:
    url = f"http://{host}:8095"
    if loopback:
        assert validate_knowledge_client_url(url, allow_remote_endpoint=False).startswith("http://")
        return
    with pytest.raises(ValueError, match="explicit approval"):
        validate_knowledge_client_url(url, allow_remote_endpoint=False)
    with pytest.raises(ValueError, match="must use HTTPS"):
        validate_knowledge_client_url(url, allow_remote_endpoint=True)


@pytest.mark.parametrize(("host", "loopback"), SIBLING_HOSTS)
def test_the_generation_client_key_exemption_follows_the_shared_judge(
    host: str, loopback: bool
) -> None:
    assert generation_loopback_endpoint(f"http://{host}:1") is loopback


_IPV4 = st.integers(min_value=0, max_value=2**32 - 1).map(ipaddress.IPv4Address)
_IPV6 = st.integers(min_value=0, max_value=2**128 - 1).map(ipaddress.IPv6Address)


def _bracket(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> str:
    return f"[{address.compressed}]" if address.version == 6 else address.compressed


@settings(max_examples=120, deadline=None)
@given(
    address=st.one_of(_IPV4, _IPV6),
    mapped=st.booleans(),
    scope=st.booleans(),
    https=st.booleans(),
    flag=st.booleans(),
)
def test_property_flagless_load_iff_canonical_loopback_literal(
    address: ipaddress.IPv4Address | ipaddress.IPv6Address,
    mapped: bool,
    scope: bool,
    https: bool,
    flag: bool,
) -> None:
    """Unsupported literals always fail. Supported remote hosts need HTTPS and approval."""

    unsupported = isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None
    if mapped and isinstance(address, ipaddress.IPv4Address):
        host = f"[::ffff:{address.compressed}]"
        unsupported = True
    elif scope and isinstance(address, ipaddress.IPv6Address):
        host = f"[{address.compressed}%25lo]"
        unsupported = True
    else:
        host = _bracket(address)
    canonical = address.is_loopback and not unsupported
    url = f"{'https' if https else 'http'}://{host}:8093/v1"
    assert endpoint_is_loopback(url) is canonical
    payload = _embedding(url, flag=flag)
    if unsupported:
        with pytest.raises(ValueError, match=UNSUPPORTED_IP_LITERAL):
            KnowledgeEmbeddingSettings.model_validate(payload)
    elif canonical or (flag and https):
        KnowledgeEmbeddingSettings.model_validate(payload)
    else:
        message = HTTPS_ONLY if flag else AUTHORIZATION
        with pytest.raises(ValueError, match=message):
            KnowledgeEmbeddingSettings.model_validate(payload)


@settings(max_examples=60, deadline=None)
@given(
    labels=st.lists(
        st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789-", min_size=1, max_size=8),
        min_size=1,
        max_size=3,
    )
)
def test_property_dns_names_are_never_loopback(labels: list[str]) -> None:
    host = ".".join(labels)
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:  # a generated label list that happens to be an IP literal is not a name
        return
    assert not endpoint_is_loopback(f"http://{host}:8093/v1")


@pytest.mark.parametrize("profile", LOOPBACK_PROFILES)
def test_tracked_loopback_profiles_load_with_the_server_owned_external_block(
    profile: str,
) -> None:
    knowledge = load_runtime_settings(profile, ROOT).settings.knowledge
    assert knowledge is not None
    embedding = knowledge.embedding
    assert embedding.provider == "openai_embeddings"
    assert embedding.allow_remote_endpoint is False
    # Decision 560: the committed loopback client reaches the Qwen3-VL-Embedding-2B service (8099;
    # 8095 is the Surya OCR service port).
    assert [entry.url for entry in embedding.endpoints] == ["http://127.0.0.1:8099/v1"]
    assert embedding.prompt_owner == "server"
    assert embedding.backend_extension_policy == "input_kind_header_v1"
    assert embedding.instruction is None
    assert embedding.service_api_key_file == "./.secrets/embedding-service.api-key"
    assert embedding.capability_evidence_sha256 == ZERO_SHA
    assert embedding.capability_evidence_path is not None
    assert "UNQUALIFIED" in embedding.capability_evidence_path
    assert knowledge.embedding_service.enabled is False


@pytest.mark.parametrize("profile", REMOTE_PROFILES)
def test_tracked_remote_profiles_use_the_server_owned_block(profile: str) -> None:
    knowledge = load_runtime_settings(profile, ROOT).settings.knowledge
    assert knowledge is not None
    embedding = knowledge.embedding
    assert embedding.allow_remote_endpoint is True
    assert all(entry.url.startswith("https://") for entry in embedding.endpoints)
    assert embedding.prompt_owner == "server"
    assert embedding.backend_extension_policy == "input_kind_header_v1"
    assert embedding.instruction is None
    assert embedding.capability_evidence_sha256 == ZERO_SHA
    assert embedding.capability_evidence_path is not None
    assert "UNQUALIFIED" in embedding.capability_evidence_path


@pytest.mark.parametrize("profile", LOOPBACK_PROFILES)
def test_knowledge_serve_setup_passes_the_managed_gate_and_stops_at_unqualified_evidence(
    profile: str, tmp_path: Path
) -> None:
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(
            load_runtime_settings(profile, ROOT).settings.model_dump(mode="python")
        ),
        ROOT,
    )
    runtime = assemble_knowledge_runtime_settings(resolved)
    assert runtime.managed_embedding is None
    assert runtime.external_embedding is not None

    def runner(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the listener must not start")

    with pytest.raises(Exception) as refusal:
        serve_curator_service(resolved, run_server=runner)
    assert IN_PROCESS_EMBEDDING_REFUSAL not in str(refusal.value)
    # The placeholder digest and the missing file are refused, never loaded.
    with pytest.raises(KnowledgeRuntimeConfigurationError, match="could not be read safely"):
        load_external_embedding_capability_evidence(runtime.external_embedding)


def test_embedding_service_example_supports_a_key_checked_loopback_listener() -> None:
    """The service example stays remote/TLS; its loopback pairing is key-checked, never keyless."""

    knowledge = load_runtime_settings("configs/dev.yaml", ROOT).settings.knowledge
    assert knowledge is not None
    client_key = knowledge.embedding.service_api_key_file
    payload = load_runtime_settings(
        "configs/services/embedding.example.yaml", ROOT
    ).settings.model_dump(mode="python")
    api = payload["embedding"]["api"]
    api.update(
        bind_host="127.0.0.1",
        allow_remote_bind=False,
        inbound_api_key_file=client_key,
        tls={
            "mode": "none",
            "certificate_file": None,
            "private_key_file": None,
            "trusted_proxy_addresses": [],
        },
    )
    settings_ = RuntimeSettings.model_validate(payload)
    assert settings_.embedding is not None
    assert settings_.embedding.api.inbound_api_key_file == client_key
    assert settings_.embedding.api.port == 8093
