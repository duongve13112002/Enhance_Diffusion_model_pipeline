"""One shared credential-shape owner for the three public-text and host checks (T93 4E, E2).

``service_contracts`` (public contract text), ``vast_host`` (foreign credentials on a rented host)
and ``gemini_vlm_provider`` (a reply that spells a key) each kept their own regex; they disagreed
(``AIza`` floor 20, 20 and 35; ``sk-ant-`` and ``sk-proj-`` seen by one or none). They now call
``route_a_credential_shape.secret_value_shaped``. Every string below is built here from parts; none
is a real or realistic credential.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction import (
    gemini_vlm_provider,
    route_a_credential_shape,
    service_contracts,
    vast_host,
)
from image_correction.route_a_credential_shape import SECRET_FAMILIES, secret_value_shaped
from image_correction.service_contracts import ImmutablePublicModel

SRC = Path(route_a_credential_shape.__file__).resolve().parent

# Test-only frozen copies of the three regexes this turn replaced (classified ``test-only``): the
# property below proves no site loses a match it had.
OLD_SERVICE_CONTRACTS = re.compile(
    r"(?:hf_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_-]{20,}|sk-[A-Za-z0-9]{20,}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)"
)
OLD_GEMINI = re.compile(r"AIza[0-9A-Za-z_-]{35}")
OLD_VAST = re.compile(r"sk-ant-|AIza[0-9A-Za-z_-]{20,}")

SHAPES = {
    "anthropic": "sk-ant-" + "x" * 12,
    "anthropic_bare_prefix": "sk-ant-",
    "openai_project": "sk-proj-" + "y" * 12,
    "openai_project_bare_prefix": "sk-proj-",
    "openai_classic": "sk-" + "a1" * 10,
    "huggingface": "hf_" + "b2" * 10,
    "google_floor": "AIza" + "c" * 20,
    "google_long": "AIza" + "d3" * 17 + "-_",
    "pem_plain": "-----BEGIN PRIVATE KEY-----",
    "pem_rsa": "-----BEGIN RSA PRIVATE KEY-----",
    "pem_ec": "-----BEGIN EC PRIVATE KEY-----",
    "pem_openssh": "-----BEGIN OPENSSH PRIVATE KEY-----",
    "pem_encrypted": "-----BEGIN ENCRYPTED PRIVATE KEY-----",
}
# Near misses that are not credentials: below the floor, wrong class or a public block.
NOT_SECRETS = (
    "",
    "plain public text",
    "AIza" + "c" * 19,
    "hf_" + "b" * 19,
    "sk-" + "a" * 19,
    "sk-ant",
    "sk-proj",
    "-----BEGIN CERTIFICATE-----",
    "-----BEGIN PUBLIC KEY-----",
)
# Kept on purpose: ``sk-`` plus 20 alphanumerics matches inside a longer word (``mask-`` and 20
# letters), as the old public-contract pattern did. A word boundary would lose matches (a key glued
# to a prefix), which this turn must not do; the false positive is recorded, not fixed here.
SUBSTRING_MATCH = "mask-" + "a" * 30


class _Public(ImmutablePublicModel):
    value: str


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_owner_recognises_every_shape_in_surrounding_text(shape: str) -> None:
    value = SHAPES[shape]
    assert secret_value_shaped(value)
    assert secret_value_shaped(f"token={value};")
    assert secret_value_shaped(f"line one\n{value}\nline three")


@pytest.mark.parametrize("text", NOT_SECRETS)
def test_the_owner_leaves_near_misses_alone(text: str) -> None:
    assert not secret_value_shaped(text)


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_service_contracts_refuse_every_shape(shape: str) -> None:
    with pytest.raises(ValidationError, match="credentials"):
        _Public(value=SHAPES[shape])


@pytest.mark.parametrize("shape", ["anthropic", "anthropic_bare_prefix", "openai_project"])
def test_service_contracts_now_refuse_the_keys_the_old_pattern_missed(shape: str) -> None:
    assert OLD_SERVICE_CONTRACTS.search(SHAPES[shape]) is None
    with pytest.raises(ValidationError):
        _Public(value=SHAPES[shape])


@pytest.mark.parametrize("text", [t for t in NOT_SECRETS if t])
def test_service_contracts_accept_the_near_misses(text: str) -> None:
    assert _Public(value=text).value == text


def test_a_word_that_ends_in_sk_dash_and_runs_on_is_still_matched_as_before() -> None:
    assert OLD_SERVICE_CONTRACTS.search(SUBSTRING_MATCH) is not None
    assert secret_value_shaped(SUBSTRING_MATCH)


# What a rented host refuses (``FOREIGN_CREDENTIAL_FAMILIES``) and what it deliberately does not:
# the Hugging Face token is the one credential the project places there, and ``sk-`` plus 20
# characters matches about 1 in 10,700 random urlsafe service keys (measured).
HOST_ACCEPTS = ("huggingface", "openai_classic")


@pytest.mark.parametrize("shape", sorted(set(SHAPES) - set(HOST_ACCEPTS)))
def test_vast_host_reports_every_foreign_shape_in_an_env_value(shape: str, tmp_path: Path) -> None:
    findings = vast_host.foreign_credential_findings(tmp_path, {"PLAIN_NAME": SHAPES[shape]}, [])
    assert findings == [{"kind": "env_value", "name": "PLAIN_NAME"}]


@pytest.mark.parametrize("shape", HOST_ACCEPTS)
def test_vast_host_keeps_the_families_it_deliberately_accepts(shape: str, tmp_path: Path) -> None:
    value = SHAPES[shape]
    assert secret_value_shaped(value)  # the owner knows the family; the host does not refuse it
    assert vast_host.foreign_credential_findings(tmp_path, {"PLAIN_NAME": value}, []) == []


@pytest.mark.parametrize("text", [t for t in NOT_SECRETS if t])
def test_vast_host_leaves_the_near_misses_alone(text: str, tmp_path: Path) -> None:
    assert vast_host.foreign_credential_findings(tmp_path, {"PLAIN_NAME": text}, []) == []


def test_a_key_file_with_a_foreign_shape_is_a_finding_and_the_hf_token_file_is_not(
    tmp_path: Path,
) -> None:
    secrets_dir = tmp_path / ".secrets"
    secrets_dir.mkdir()
    (secrets_dir / "huggingface.token").write_text(SHAPES["huggingface"], encoding="utf-8")
    (secrets_dir / "qwen-service.api-key").write_text(SHAPES["openai_project"], encoding="utf-8")
    findings = vast_host.foreign_credential_findings(tmp_path, {}, ["qwen-service.api-key"])
    assert findings == [{"kind": "secret_value", "name": "qwen-service.api-key"}]


def test_the_host_families_are_known_to_the_owner_and_exclude_the_two_it_accepts() -> None:
    families = set(vast_host.FOREIGN_CREDENTIAL_FAMILIES)
    assert families <= set(SECRET_FAMILIES)
    assert not families & {"huggingface", "openai_key"}


@pytest.mark.parametrize("families", [(), ("not_a_family",), ("google", "typo")])
def test_a_misspelt_or_empty_family_list_is_refused(families: tuple[str, ...]) -> None:
    with pytest.raises(ValueError, match="families"):
        secret_value_shaped(SHAPES["google_floor"], families=families)


def test_a_random_looking_service_key_with_an_sk_run_is_not_a_host_finding() -> None:
    key = "Zq9" + "sk-" + "a" * 25 + "Z"  # 1 in 10,700 random urlsafe keys looks like this
    assert secret_value_shaped(key)
    assert not vast_host._foreign_value_shaped(key)


@pytest.mark.parametrize("length", [20, 27, 34])
def test_the_google_floor_is_the_strictest_of_the_old_sites(length: int) -> None:
    value = "AIza" + "e" * length
    assert OLD_GEMINI.search(value) is None  # the old Gemini site needed exactly 35
    assert OLD_SERVICE_CONTRACTS.search(value) and OLD_VAST.search(value)
    assert secret_value_shaped(value)


# Fixed dummies built here, never read from a file: a few per family the old host pattern knew
# (anthropic, google) and the two the host now adds (openai_project, pem_private_key).
HOST_DUMMIES = (
    "sk-ant-" + "a" * 20,
    "sk-ant-api03-" + "B" * 40,
    "xx sk-ant-short",
    "AIza" + "c" * 35,
    "AIza" + "D1_-" * 6,
    "key=AIza" + "e" * 20 + " tail",
    "AIza" + "f" * 19,
    "sk-proj-" + "g" * 30,
    "-----BEGIN " + "PRIVATE KEY-----",
    "-----BEGIN " + "OPENSSH PRIVATE KEY-----",
    "hf_" + "i" * 34,
    "plain text without a key",
    "",
)


def test_the_host_check_matches_every_dummy_the_old_host_pattern_matched() -> None:
    old = {text for text in HOST_DUMMIES if OLD_VAST.search(text)}
    new = {text for text in HOST_DUMMIES if vast_host._foreign_value_shaped(text)}
    assert old  # the set exercises the old pattern at all
    assert old <= new, sorted(old - new)  # the measured count of lost matches is 0
    assert new - old  # and the host now also catches the two families it did not know


_BODY = st.text(alphabet="abcXYZ019_-", min_size=0, max_size=60)
_NOISE = st.text(alphabet="ab -=;\n", max_size=6)


@given(
    prefix=st.sampled_from(["AIza", "hf_", "sk-", "sk-ant-", "-----BEGIN ", "-----BEGIN RSA "]),
    body=_BODY,
    tail=st.sampled_from(["", "PRIVATE KEY-----", " PRIVATE KEY-----"]),
    left=_NOISE,
    right=_NOISE,
)
def test_no_site_loses_a_match_it_had(
    prefix: str, body: str, tail: str, left: str, right: str
) -> None:
    text = left + prefix + body + tail + right
    for old in (OLD_SERVICE_CONTRACTS, OLD_GEMINI):
        if old.search(text):
            assert secret_value_shaped(text), (old.pattern, text)
    # The host calls the owner with its own families; it must keep every match it had.
    if OLD_VAST.search(text):
        assert vast_host._foreign_value_shaped(text), text


def test_the_owner_is_a_stdlib_only_leaf_with_no_project_import() -> None:
    path = SRC / "route_a_credential_shape.py"
    tree = ast.parse(path.read_text(encoding="utf-8"), feature_version=(3, 10))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "a relative import would join the package graph"
            modules.add((node.module or "").split(".")[0])
    assert modules <= {"__future__", "collections", "re", "typing", "unicodedata"}, modules


def _module_level_imports(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add(("." * node.level) + (node.module or ""))
    return found


def test_vast_host_stays_stdlib_only_at_import_and_reaches_the_owner_lazily() -> None:
    path = SRC / "vast_host.py"
    assert not {m for m in _module_level_imports(path) if m.split(".")[0] == "image_correction"}
    text = path.read_text(encoding="utf-8")
    assert "route_a_credential_shape" in text  # imported inside the function that needs it


@pytest.mark.parametrize("name", ["service_contracts", "vast_host", "gemini_vlm_provider"])
def test_no_site_keeps_its_own_credential_regex(name: str) -> None:
    source = (SRC / f"{name}.py").read_text(encoding="utf-8")
    for marker in ("AIza", "sk-ant-", "hf_[", "PRIVATE KEY"):
        assert marker not in source, (name, marker)
    assert "secret_value_shaped" in source


def test_the_three_sites_still_expose_what_their_callers_import() -> None:
    assert callable(vast_host.foreign_credential_findings)
    assert service_contracts.ImmutablePublicModel is ImmutablePublicModel
    assert gemini_vlm_provider is not None
