"""CPU loopback composition regressions adapted from the independent Opus B3 probes.

Test-only: every key, certificate and project root is generated under pytest's
project-local basetemp. No real ``.secrets`` directory is touched.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import dataclasses
import datetime as dt
import ipaddress
import json
import logging
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from openai import APIError
from test_loopback_test_security import KEY, OTHER_KEY, PROFILES, _profile, _root, _write_key
from wp12_tls_material import (
    loopback_server,
    new_authority,
    pem_certificate,
    pem_key,
    self_signed_pair,
    write_owned,
)

import image_correction
from image_correction import config as cfg
from image_correction.config import (
    ConfigurationError,
    RuntimeSettings,
    project_service_secret_loader,
    resolve_runtime_settings,
)
from image_correction.endpoint_settings import set_section_url
from image_correction.secrets import SecretLoadError
from image_correction.service_boundary import (
    ServiceBoundaryError,
    load_inbound_security,
)
from tests.support.qualification import TEST_QUALIFICATION


class _CompositionStopError(Exception):
    """Sentinel that ends a composition right after the inspected boundary."""


@pytest.mark.skipif(os.name != "nt", reason="Windows extended drive spelling")
@pytest.mark.parametrize("prefixed", ["candidate", "root", "both"])
@pytest.mark.parametrize("private_root", ["project", "active", "other"])
def test_extended_drive_private_comparison(
    tmp_path: Path, private_root: str, prefixed: str
) -> None:
    from image_correction import outbound_tls as tls

    def spell(path: Path, side: str) -> Path:
        return Path("\\\\?\\" + str(path)) if prefixed in (side, "both") else path

    project = spell(tmp_path, "root")
    active = spell(tmp_path / ".tmp" / "active", "root")
    root = {"project": project, "active": active, "other": project / ".tmp" / "other"}[private_root]
    plain_root = {
        "project": tmp_path,
        "active": tmp_path / ".tmp" / "active",
        "other": tmp_path / ".tmp" / "other",
    }[private_root]
    candidate = spell(plain_root / ".secrets" / "ca.pem", "candidate")
    assert tls._under_secrets(root, candidate)
    assert tls._under_secrets_lexically(root, candidate)
    assert tls._is_forbidden_location(project, (candidate,), active)
    if private_root != "project":
        assert tls._under_generated_run_secrets(project, candidate)


def test_windows_long_spelling_refuses_other_platforms(monkeypatch: pytest.MonkeyPatch) -> None:
    from image_correction import outbound_tls as tls

    monkeypatch.setattr(tls.sys, "platform", "linux")
    with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        tls._windows_long_spelling(Path("ca.pem"))


@pytest.mark.parametrize("prefixed", ["candidate", "root", "both"])
@pytest.mark.parametrize("private_root", ["project", "active", "other"])
def test_mixed_unc_private_identity_without_filesystem_access(
    monkeypatch: pytest.MonkeyPatch, prefixed: str, private_root: str
) -> None:
    from pathlib import PureWindowsPath
    from types import SimpleNamespace

    from image_correction import outbound_tls as tls

    class IdentityPath(PureWindowsPath):
        def resolve(self, *, strict: bool = False):
            return self

    monkeypatch.setattr(tls, "Path", IdentityPath)
    monkeypatch.setattr(tls, "os", SimpleNamespace(path=SimpleNamespace(abspath=str)))
    plain = IdentityPath(r"\\qa-no-io\share\project")

    def spell(path, side):
        return IdentityPath("\\\\?\\UNC\\" + str(path)[2:]) if prefixed in (side, "both") else path

    project = spell(plain, "root")
    active = spell(plain / ".tmp" / "active", "root")
    suffix = {"project": (), "active": (".tmp", "active"), "other": (".tmp", "other")}
    root = spell(plain.joinpath(*suffix[private_root]), "root")
    candidate = spell(plain.joinpath(*suffix[private_root], ".secrets", "ca.pem"), "candidate")
    assert tls._under_secrets(root, candidate)
    assert tls._under_secrets_lexically(root, candidate)
    assert tls._is_forbidden_location(project, (candidate,), active)
    public = spell(plain / "tls-public" / "ca.pem", "candidate")
    assert not tls._is_forbidden_location(project, (public,), active)
    if private_root != "project":
        assert tls._under_generated_run_secrets(project, candidate)
    assert tls._is_generated_run_root(project, active)


def test_import_origin_is_the_selected_source() -> None:
    expected = Path(
        os.environ.get("B3_EXPECTED_SRC", str(Path(__file__).resolve().parents[2] / "src"))
    ).resolve()
    assert Path(image_correction.__file__).resolve().is_relative_to(expected)
    assert Path(cfg.__file__).resolve().is_relative_to(expected)


def _canonical(tmp_path: Path) -> None:
    """A dummy *canonical* credential set; any fallback would read OTHER_KEY."""

    (tmp_path / ".secrets").mkdir(exist_ok=True)
    _write_key(tmp_path, OTHER_KEY)
    self_signed_pair(tmp_path, "tls")


def _resolved(tmp_path: Path, kind: str, run_id: str = "b3-one", **edits: Any) -> Any:
    raw = _profile(kind, run_id)
    for dotted, value in edits.items():
        node = raw
        parts = dotted.split("__")
        for part in parts[:-1]:
            node = node[part]
        node[parts[-1]] = value
    return resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


# Probe 1: canonical loader is never consulted in test mode.


def test_p1_spy_proves_no_canonical_loader_in_test_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _canonical(tmp_path)
    scoped = _root(tmp_path, "b3-one")
    resolved = _resolved(tmp_path, "vlm")
    roots: list[Path] = []
    real = cfg.SecretLoader

    class Spy(real):  # type: ignore[misc, valid-type]
        def load(self, configured_path: Any) -> Any:
            roots.append(self.paths.root)
            return super().load(configured_path)

    monkeypatch.setattr(cfg, "SecretLoader", Spy)
    # Missing dummy file: must fail, never fall back to the canonical OTHER_KEY.
    with pytest.raises(SecretLoadError):
        project_service_secret_loader(resolved).load(".secrets/service.key")
    assert roots == [scoped]
    _write_key(scoped, KEY)
    assert project_service_secret_loader(resolved).load(".secrets/service.key").value == KEY
    assert all(root == scoped for root in roots)
    # Missing run root: refused before any loader is constructed or read.
    roots.clear()
    (scoped / ".secrets" / "service.key").unlink()
    (scoped / ".secrets").rmdir()
    scoped.rmdir()
    with pytest.raises(ConfigurationError):
        project_service_secret_loader(resolved)
    assert roots == []


def test_p1_normal_mode_unchanged_loader_root(tmp_path: Path) -> None:
    _canonical(tmp_path)
    raw = _profile("vlm")
    raw["loopback_test_security"] = None
    raw["model_setup"]["hf_token_file"] = "./.secrets/huggingface.token"
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    loader = project_service_secret_loader(resolved)
    assert resolved.service_credential_root is None
    assert loader.paths.root == tmp_path and loader.max_bytes == 8192
    assert loader.load(".secrets/service.key").value == OTHER_KEY


# Probe 2: real compositions, duck types, mutated context, concurrency.


def _spy_boundary(monkeypatch: pytest.MonkeyPatch, module: Any, stop: bool = True) -> list[Any]:
    captured: list[Any] = []

    def spy(*args: Any, **kwargs: Any) -> Any:
        security = load_inbound_security(*args, **kwargs)
        captured.append(security)
        if stop:
            raise _CompositionStopError()
        return security

    monkeypatch.setattr(module, "load_inbound_security", spy)
    return captured


def _never(*_args: Any, **_kwargs: Any) -> Any:
    raise AssertionError("must not be reached")


@pytest.mark.parametrize("kind", ["vlm", "sam3", "editor", "embedding", "knowledge", "correction"])
def test_p2_real_inbound_compositions_use_scoped_material(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from image_correction import (
        correction_production,
        embedding_server,
        knowledge_server,
        managed_service_server,
        vlm_gateway,
    )

    _canonical(tmp_path)
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    if kind == "knowledge":
        write_owned(tmp_path, "tls/internal-ca.pem", pem_certificate(new_authority("k CA")))
    resolved = _resolved(tmp_path, kind)
    if kind == "vlm":
        captured = _spy_boundary(monkeypatch, vlm_gateway)
        call = lambda: vlm_gateway.serve_vlm_gateway(  # noqa: E731
            resolved, run_server=_never, pool_factory=_never
        )
    elif kind == "sam3":
        captured = _spy_boundary(monkeypatch, managed_service_server)
        call = lambda: managed_service_server.serve_sam3_service(  # noqa: E731
            resolved, run_server=_never
        )
    elif kind == "editor":
        captured = _spy_boundary(monkeypatch, managed_service_server)
        service_id = resolved.settings.editor.local.service.service_id
        call = lambda: managed_service_server.serve_editor_service(  # noqa: E731
            resolved, service_id=service_id, run_server=_never
        )
    elif kind == "embedding":
        captured = _spy_boundary(monkeypatch, embedding_server)
        call = lambda: embedding_server.compose_managed_embedding_service(resolved)  # noqa: E731
    elif kind == "knowledge":
        captured = _spy_boundary(monkeypatch, knowledge_server)
        call = lambda: knowledge_server.compose_curator_service(resolved)  # noqa: E731
    else:
        captured = _spy_boundary(monkeypatch, correction_production)
        call = lambda: correction_production.serve_correction_jobs(  # noqa: E731
            resolved, run_server=_never
        )
    with pytest.raises(_CompositionStopError):
        call()
    assert len(captured) == 1
    security = captured[0]
    assert security.api_key is not None and security.api_key.value == KEY
    assert security.certificate_file.is_relative_to(scoped)
    assert security.private_key_file.is_relative_to(scoped)


def test_p2_knowledge_composition_outbound_loader_is_scoped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import knowledge_server

    _canonical(tmp_path)
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    for root, value in ((scoped, KEY), (tmp_path, OTHER_KEY)):
        write_owned(root, ".secrets/embedding-service.api-key", value.encode())
    ca = new_authority("knowledge CA")
    write_owned(tmp_path, "tls/internal-ca.pem", pem_certificate(ca))
    resolved = _resolved(tmp_path, "knowledge")
    _spy_boundary(monkeypatch, knowledge_server, stop=False)
    loaders: list[Any] = []

    def capture(*_args: Any, secret_loader: Any, **_kwargs: Any) -> Any:
        loaders.append(secret_loader)
        raise _CompositionStopError()

    monkeypatch.setattr(knowledge_server, "compose_production_embedding_runtime", capture)
    with pytest.raises(_CompositionStopError):
        knowledge_server.compose_curator_service(resolved)
    assert loaders and loaders[0].load(".secrets/embedding-service.api-key").value == KEY
    assert KEY not in repr(loaders[0])


@pytest.mark.parametrize("entry", ["sam3", "correction"])
def test_p2_duck_typed_test_mode_context_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, entry: str
) -> None:
    """A duck-typed context cannot select canonical keys for a test profile."""

    from image_correction import correction_production, managed_service_server

    _canonical(tmp_path)
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    resolved = _resolved(tmp_path, entry)
    duck = SimpleNamespace(
        **{f.name: getattr(resolved, f.name) for f in dataclasses.fields(resolved)}
    )
    assert duck.settings.loopback_test_security is not None
    module = managed_service_server if entry == "sam3" else correction_production
    captured = _spy_boundary(monkeypatch, module)
    with pytest.raises(
        managed_service_server.ManagedServiceServerError
        if entry == "sam3"
        else correction_production.CorrectionProductionError
    ):
        if entry == "sam3":
            managed_service_server.serve_sam3_service(duck, run_server=_never)
        else:
            correction_production.serve_correction_jobs(duck, run_server=_never)
    assert captured == []


def test_p2_replaced_settings_after_resolution_are_revalidated(tmp_path: Path) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    resolved = _resolved(tmp_path, "vlm")
    listener = resolved.settings.vision.service.model_copy(
        update={"bind_host": "0.0.0.0", "allow_remote_bind": True}
    )
    tampered_settings = resolved.settings.model_copy(
        update={"vision": resolved.settings.vision.model_copy(update={"service": listener})}
    )
    tampered = dataclasses.replace(resolved, settings=tampered_settings)
    with pytest.raises(ConfigurationError):
        project_service_secret_loader(tampered)
    cloud = dataclasses.replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"policy": resolved.settings.policy.model_copy(update={"allow_cloud": True})}
        ),
    )
    with pytest.raises(ConfigurationError):
        project_service_secret_loader(cloud)
    # Disabling the mode on an already-resolved test context must not silently go canonical.
    normal = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"loopback_test_security": None})
    )
    with pytest.raises(ConfigurationError):
        project_service_secret_loader(normal)


@pytest.mark.parametrize("kind", ["sam3", "correction", "editor"])
def test_mode_dropped_after_resolution_keeps_the_run_root_forbidden(
    tmp_path: Path, kind: str
) -> None:
    """A typed context whose settings later drop test mode still forbids its run root.

    Independent QA P3-A3-1: without this, a helper returning ``None`` in the normal
    branch would admit a public CA junctioned into the temporary private directory.
    """

    scoped = _root(tmp_path, "b3-one")
    resolved = _resolved(tmp_path, kind)
    assert cfg.outbound_ca_forbidden_secret_root(resolved) == resolved.service_credential_root
    dropped = dataclasses.replace(
        resolved, settings=resolved.settings.model_copy(update={"loopback_test_security": None})
    )
    forbidden = cfg.outbound_ca_forbidden_secret_root(dropped)
    assert forbidden is not None
    assert forbidden == resolved.service_credential_root
    assert Path(forbidden).resolve().is_relative_to(scoped.resolve())


@pytest.mark.parametrize("variant", ["plaintext", "keyless", "proxy"])
def test_p2_inbound_guard_rejects_caller_supplied_weaker_listener(
    tmp_path: Path, variant: str
) -> None:
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    self_signed_pair(scoped, "tls")
    resolved = _resolved(tmp_path, "vlm")
    service = resolved.settings.vision.service
    tls = (
        service.tls
        if variant == "keyless"
        else SimpleNamespace(mode="none" if variant == "plaintext" else "proxy")
    )
    key = None if variant == "keyless" else service.inbound_api_key_file
    with pytest.raises(ServiceBoundaryError):
        load_inbound_security(
            resolved.project_paths, inbound_api_key_file=key, tls=tls, credential_context=resolved
        )


def test_p2_foreign_images_binding_is_refused(tmp_path: Path) -> None:
    from image_correction.external_openai_services import (
        ExternalServiceConfigurationError,
        openai_images_credential_provider,
    )

    scoped = _root(tmp_path, "b3-one")
    write_owned(scoped, ".secrets/other.key", KEY.encode())
    resolved = _resolved(tmp_path, "correction")
    binding = next(iter(resolved.settings.editor.openai_images_routes.values()))
    foreign = binding.model_copy(
        update={"service_api_key_file": ".secrets/other.key", "base_url": "https://203.0.113.9/v1"}
    )
    with pytest.raises(ExternalServiceConfigurationError):
        openai_images_credential_provider(resolved, foreign)


def test_p2_two_concurrent_contexts_never_cross(tmp_path: Path) -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    one_root = _root(tmp_path, "b3-one")
    two_root = _root(tmp_path, "b3-two")
    _write_key(one_root, KEY)
    _write_key(two_root, OTHER_KEY)
    one = _resolved(tmp_path, "correction", "b3-one")
    two = _resolved(tmp_path, "correction", "b3-two")

    # Each Windows load spawns a bounded ACL probe; 64 loads on 8 threads exceeded that bound
    # on a hosted CI runner. Interleaving, not volume, is what proves contexts never cross.
    loads, workers = 16, 4
    # The first ``workers`` loads, two per context, register and then meet at a barrier right
    # before loading, so both contexts are provably active at the load boundary together; a
    # serialized schedule would time out the barrier.
    start = threading.Barrier(workers, timeout=30)
    lock = threading.Lock()
    active: set[int] = set()
    overlaps: list[frozenset[int]] = []

    def read(index: int) -> str:
        context = (one, two)[index % 2]
        with lock:
            active.add(index)
        try:
            if index < workers:
                start.wait()
                with lock:
                    overlaps.append(frozenset(i % 2 for i in active))
            return project_service_secret_loader(context).load(".secrets/service.key").value
        finally:
            with lock:
                active.discard(index)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        values = list(pool.map(read, range(loads)))
    assert values == [KEY if i % 2 == 0 else OTHER_KEY for i in range(loads)]
    assert frozenset({0, 1}) in overlaps


# Probe 3: path forms, links, file material.


@pytest.mark.parametrize(
    "bad",
    [
        ".tmp/nul",
        ".tmp/con",
        ".tmp/com1",
        ".tmp/b3-one/",
        ".tmp/b3-one/.secrets",
        "/.tmp/b3-one",
        r"\\?\D:\x\.tmp\b3-one",
        "D:.tmp/b3-one",
        ".tmp/b3-one.",
        ".tmp/b3-one::$DATA",
        ".tmp/" + "a" * 129,
        "",
    ],
)
def test_p3_root_grammar_refusals(tmp_path: Path, bad: str) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("vlm")
    raw["loopback_test_security"]["credential_project_root"] = bad
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


def test_p3_surrounding_whitespace_is_stripped_not_aliased(tmp_path: Path) -> None:
    """Records behavior: FrozenConfigModel strips whitespace before the root grammar."""

    _root(tmp_path, "b3-one")
    raw = _profile("vlm")
    raw["loopback_test_security"]["credential_project_root"] = " .tmp/b3-one "
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    assert resolved.settings.loopback_test_security.credential_project_root == ".tmp/b3-one"


def test_p3_on_disk_case_difference_outcome(tmp_path: Path) -> None:
    """Records the observed outcome; Windows directories are case-insensitive."""

    on_disk = tmp_path / ".tmp" / "B3-Case"
    (on_disk / ".secrets").mkdir(parents=True)
    _write_key(on_disk, KEY)
    raw = _profile("vlm", "b3-case")
    settings = RuntimeSettings.model_validate(raw)
    try:
        resolved = resolve_runtime_settings(settings, tmp_path)
        outcome = f"accepted:{resolved.service_credential_root.name}"
        assert project_service_secret_loader(resolved).load(".secrets/service.key").value == KEY
    except ConfigurationError:
        outcome = "refused"
    print("CASE_PROBE", os.name, outcome)


def _junction(link: Path, target: Path) -> None:
    if os.name != "nt":
        pytest.skip("directory junctions are Windows-only")
    completed = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(target)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"junction unavailable: {completed.stderr.strip()}")


def _unjunction(link: Path) -> None:
    with contextlib.suppress(OSError):
        os.rmdir(link)


def test_p3_run_root_junction_alias_is_refused(tmp_path: Path) -> None:
    target = _root(tmp_path, "b3-two")
    _write_key(target, KEY)
    link = tmp_path / ".tmp" / "b3-one"
    _junction(link, target)
    try:
        with pytest.raises(ConfigurationError):
            _resolved(tmp_path, "vlm")
    finally:
        _unjunction(link)


def test_p3_run_root_junction_to_canonical_secrets_is_refused(tmp_path: Path) -> None:
    _canonical(tmp_path)
    (tmp_path / ".tmp").mkdir()
    link = tmp_path / ".tmp" / "b3-one"
    _junction(link, tmp_path / ".secrets")
    try:
        with pytest.raises(ConfigurationError):
            _resolved(tmp_path, "vlm")
    finally:
        _unjunction(link)


def test_p3_tmp_itself_junctioned_is_refused(tmp_path: Path) -> None:
    real_tmp = tmp_path / "elsewhere"
    (real_tmp / "b3-one" / ".secrets").mkdir(parents=True)
    _junction(tmp_path / ".tmp", real_tmp)
    try:
        with pytest.raises(ConfigurationError):
            _resolved(tmp_path, "vlm")
    finally:
        _unjunction(tmp_path / ".tmp")


def test_p3_run_secrets_junction_to_canonical_is_refused_at_read(tmp_path: Path) -> None:
    _canonical(tmp_path)
    run = tmp_path / ".tmp" / "b3-one"
    run.mkdir(parents=True)
    _junction(run / ".secrets", tmp_path / ".secrets")
    try:
        resolved = _resolved(tmp_path, "vlm")
        with pytest.raises(SecretLoadError):
            project_service_secret_loader(resolved).load(".secrets/service.key")
        with pytest.raises(ServiceBoundaryError):
            service = resolved.settings.vision.service
            load_inbound_security(
                resolved.project_paths,
                inbound_api_key_file=service.inbound_api_key_file,
                tls=service.tls,
                credential_context=resolved,
            )
    finally:
        _unjunction(run / ".secrets")


def test_p3_hard_link_is_indistinguishable_and_accepted(tmp_path: Path) -> None:
    """Records a residual limit: a hard link to a canonical file loads its content."""

    _canonical(tmp_path)
    scoped = _root(tmp_path, "b3-one")
    try:
        os.link(tmp_path / ".secrets" / "service.key", scoped / ".secrets" / "service.key")
    except OSError as error:
        pytest.skip(f"hard link unavailable: {error}")
    resolved = _resolved(tmp_path, "vlm")
    assert project_service_secret_loader(resolved).load(".secrets/service.key").value == OTHER_KEY


@pytest.mark.parametrize(
    "material",
    ["oversize", "short", "two_lines", "empty", "spaces", "nul"],
)
def test_p3_bad_key_material_is_refused(tmp_path: Path, material: str) -> None:
    scoped = _root(tmp_path, "b3-one")
    self_signed_pair(scoped, "tls")
    value = {
        "oversize": b"A" * 8193,
        "short": b"abc",
        "two_lines": (KEY + "\n" + KEY).encode(),
        "empty": b"",
        "spaces": (" " + KEY).encode(),
        "nul": (KEY + "\x00").encode(),
    }[material]
    write_owned(scoped, ".secrets/service.key", value)
    resolved = _resolved(tmp_path, "vlm")
    service = resolved.settings.vision.service
    with pytest.raises(ServiceBoundaryError) as caught:
        load_inbound_security(
            resolved.project_paths,
            inbound_api_key_file=service.inbound_api_key_file,
            tls=service.tls,
            credential_context=resolved,
        )
    assert KEY not in str(caught.value)


def test_p3_broad_acl_is_refused(tmp_path: Path) -> None:
    if os.name != "nt":
        pytest.skip("Windows ACL probe")
    scoped = _root(tmp_path, "b3-one")
    _write_key(scoped, KEY)
    target = scoped / ".secrets" / "service.key"
    granted = subprocess.run(
        ["icacls", str(target), "/grant", "*S-1-1-0:(R)"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert granted.returncode == 0, granted.stderr
    resolved = _resolved(tmp_path, "vlm")
    with pytest.raises(SecretLoadError):
        project_service_secret_loader(resolved).load(".secrets/service.key")


@pytest.mark.parametrize("where", ["scoped_secrets", "junction_into_scoped"])
def test_p3_public_ca_inside_temporary_private_directory(tmp_path: Path, where: str) -> None:
    """Brief: public CA files must not resolve into canonical OR temporary private dirs."""

    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    scoped = _root(tmp_path, "b3-one")
    authority = new_authority("probe CA")
    write_owned(scoped, ".secrets/ca.pem", pem_certificate(authority))
    if where == "scoped_secrets":
        configured = ".tmp/b3-one/.secrets/ca.pem"
    else:
        _junction(tmp_path / "tls", scoped / ".secrets")
        configured = "tls/ca.pem"
    raw = _profile("correction")
    for binding in (
        raw["vision"],
        raw["segmentation"],
        *raw["editor"]["openai_images_routes"].values(),
    ):
        binding["tls_ca_bundle_file"] = configured
    try:
        with pytest.raises((ValueError, ConfigurationError)):
            resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
        with pytest.raises(OutboundTlsError):
            resolve_ca_bundle(cfg.ProjectPaths(tmp_path), configured, forbidden_secret_root=scoped)
    finally:
        if where == "junction_into_scoped":
            _unjunction(tmp_path / "tls")


@pytest.mark.parametrize("binding", ["vision", "segmentation", "images", "knowledge_embedding"])
@pytest.mark.parametrize("where", ["direct", "junction"])
def test_public_ca_location_is_checked_for_each_outbound_binding(
    tmp_path: Path, binding: str, where: str
) -> None:
    scoped = _root(tmp_path, "b3-one")
    configured = ".tmp/b3-one/.secrets/ca.pem" if where == "direct" else "tls/ca.pem"
    if where == "junction":
        _junction(tmp_path / "tls", scoped / ".secrets")
    raw = _profile("knowledge" if binding == "knowledge_embedding" else "correction")
    if binding == "images":
        target = next(iter(raw["editor"]["openai_images_routes"].values()))
    elif binding == "knowledge_embedding":
        target = raw["knowledge"]["embedding"]
    else:
        target = raw[binding]
    target["tls_ca_bundle_file"] = configured
    try:
        if where == "direct":
            with pytest.raises(ValueError, match="CA bundle"):
                RuntimeSettings.model_validate(raw)
        else:
            with pytest.raises(ConfigurationError, match="CA bundle"):
                resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
        from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

        with pytest.raises(OutboundTlsError):
            resolve_ca_bundle(cfg.ProjectPaths(tmp_path), configured, forbidden_secret_root=scoped)
    finally:
        if where == "junction":
            _unjunction(tmp_path / "tls")


def test_public_ca_outside_private_root_is_admitted(tmp_path: Path) -> None:
    from image_correction.outbound_tls import resolve_ca_bundle

    scoped = _root(tmp_path, "b3-one")
    ca = new_authority("public loopback CA")
    write_owned(tmp_path, "tls/internal-ca.pem", pem_certificate(ca))
    resolved = _resolved(tmp_path, "correction")
    assert (
        resolve_ca_bundle(
            resolved.project_paths,
            "tls/internal-ca.pem",
            forbidden_secret_root=scoped,
        )
        == tmp_path / "tls" / "internal-ca.pem"
    )


def test_normal_mode_keeps_other_run_ca_behavior(tmp_path: Path) -> None:
    from image_correction.outbound_tls import resolve_ca_bundle

    other = _root(tmp_path, "b3-two")
    write_owned(other, ".secrets/ca.pem", pem_certificate(new_authority("normal mode CA")))
    assert (
        resolve_ca_bundle(cfg.ProjectPaths(tmp_path), ".tmp/b3-two/.secrets/ca.pem")
        == other / ".secrets" / "ca.pem"
    )


def test_public_ca_in_current_run_is_admitted(tmp_path: Path) -> None:
    from image_correction.outbound_tls import resolve_ca_bundle

    scoped = _root(tmp_path, "b3-one")
    ca = new_authority("current run public CA")
    write_owned(scoped, "tls/ca.pem", pem_certificate(ca))
    resolved = _resolved(tmp_path, "correction")
    assert (
        resolve_ca_bundle(
            resolved.project_paths,
            ".tmp/b3-one/tls/ca.pem",
            forbidden_secret_root=resolved.service_credential_root,
        )
        == scoped / "tls" / "ca.pem"
    )


def test_public_ca_in_another_run_private_directory_is_refused(tmp_path: Path) -> None:
    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    write_owned(other, ".secrets/ca.pem", pem_certificate(new_authority("other run CA")))
    raw = _profile("correction")
    for binding in (
        raw["vision"],
        raw["segmentation"],
        *raw["editor"]["openai_images_routes"].values(),
    ):
        binding["tls_ca_bundle_file"] = ".tmp/b3-two/.secrets/ca.pem"
    with pytest.raises(ConfigurationError, match="loopback test CA bundle location is invalid"):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    resolved = _resolved(tmp_path, "correction")
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        resolve_ca_bundle(
            resolved.project_paths,
            ".tmp/b3-two/.secrets/ca.pem",
            forbidden_secret_root=resolved.service_credential_root,
        )


def test_public_ca_traversal_into_another_run_is_refused(tmp_path: Path) -> None:
    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    write_owned(other, ".secrets/ca.pem", pem_certificate(new_authority("other run CA")))
    resolved = _resolved(tmp_path, "correction")
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        resolve_ca_bundle(
            resolved.project_paths,
            ".tmp/b3-one/../b3-two/.secrets/ca.pem",
            forbidden_secret_root=resolved.service_credential_root,
        )


@pytest.mark.parametrize("link_kind", ["symlink", "junction"])
def test_public_ca_link_into_another_run_private_directory_is_refused(
    tmp_path: Path, link_kind: str
) -> None:
    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    write_owned(other, ".secrets/ca.pem", pem_certificate(new_authority("other run CA")))
    link = tmp_path / "tls"
    if link_kind == "symlink":
        try:
            link.symlink_to(other / ".secrets", target_is_directory=True)
        except OSError as error:
            pytest.skip(f"directory symlink unavailable: {error}")
    else:
        _junction(link, other / ".secrets")
    project_paths = cfg.ProjectPaths(tmp_path)
    try:
        with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            resolve_ca_bundle(
                project_paths,
                "tls/ca.pem",
                forbidden_secret_root=tmp_path / ".tmp" / "b3-one",
            )
    finally:
        if link_kind == "symlink":
            with contextlib.suppress(OSError):
                link.unlink()
        else:
            _unjunction(link)


@pytest.mark.parametrize("link_kind", ["symlink", "junction"])
def test_other_run_private_directory_junction_to_public_ca_is_refused(
    tmp_path: Path, link_kind: str
) -> None:
    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    public_target = other / "tls"
    public_target.mkdir()
    (public_target / "ca.pem").write_bytes(pem_certificate(new_authority("outward alias CA")))
    private_spelling = other / ".secrets"
    private_spelling.rmdir()
    if link_kind == "symlink":
        try:
            private_spelling.symlink_to(public_target, target_is_directory=True)
        except OSError as error:
            pytest.skip(f"directory symlink unavailable: {error}")
    else:
        _junction(private_spelling, public_target)

    resolved = _resolved(tmp_path, "correction")
    try:
        raw = _profile("correction")
        for binding in (
            raw["vision"],
            raw["segmentation"],
            *raw["editor"]["openai_images_routes"].values(),
        ):
            binding["tls_ca_bundle_file"] = ".tmp/b3-two/.secrets/ca.pem"
        with pytest.raises(ConfigurationError, match="loopback test CA bundle location is invalid"):
            resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
        with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            resolve_ca_bundle(
                resolved.project_paths,
                ".tmp/b3-two/.secrets/ca.pem",
                forbidden_secret_root=resolved.service_credential_root,
            )
    finally:
        if link_kind == "symlink":
            with contextlib.suppress(OSError):
                private_spelling.unlink()
        else:
            _unjunction(private_spelling)


@pytest.mark.parametrize("private_root", ["project", "active", "other"])
@pytest.mark.parametrize("component", [".secrets", ".secrets ", ".SECRETS..."])
def test_private_ca_outward_junction_equivalent_spelling_is_refused(
    tmp_path: Path, private_root: str, component: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import outbound_tls as tls

    active = _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    resolved = _resolved(tmp_path, "correction")
    root = {"project": tmp_path, "active": active, "other": other}[private_root]
    target = tmp_path / "tls-public"
    target.mkdir()
    ca = target / "ca.pem"
    ca.write_bytes(pem_certificate(new_authority("outward spelling CA")))
    private = root / ".secrets"
    if private.exists():
        private.rmdir()
    _junction(private, target)
    configured = (root.relative_to(tmp_path) / component / "ca.pem").as_posix()
    parsed: list[Path | None] = []
    resolution_calls: list[str | Path] = []
    original_resolve = cfg.ProjectPaths.resolve

    def tracked_resolve(self: cfg.ProjectPaths, candidate: str | Path, **kwargs: Any) -> Path:
        resolution_calls.append(candidate)
        return original_resolve(self, candidate, **kwargs)

    monkeypatch.setattr(tls, "client_verify", lambda path: parsed.append(path))
    monkeypatch.setattr(cfg.ProjectPaths, "resolve", tracked_resolve)
    try:
        with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            tls.resolve_ca_bundle(resolved.project_paths, configured, forbidden_secret_root=active)
        assert parsed == []
        assert resolution_calls == []
        # Project private paths can fail in schema validation; generated roots
        # fail in runtime validation (or active-root revalidation after linking).
        raw = _profile("correction")
        raw["vision"]["tls_ca_bundle_file"] = configured
        with pytest.raises(ValueError, match=r"(CA bundle|tls_ca_bundle_file|credential root)"):
            resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    finally:
        _unjunction(private)


@pytest.mark.parametrize("component", [".secrets ", ".SECRETS...", ".SeCrEtS. ."])
def test_private_ca_lexical_component_identity_is_conservative(component: str) -> None:
    from image_correction.outbound_tls import _lexical_component_key

    # Runs on POSIX too, where these names are distinct but deliberately refused.
    assert _lexical_component_key(component) == ".secrets"
    assert _lexical_component_key(".secrets-backup") == ".secrets-backup"


@pytest.mark.parametrize("stream", ["::$DATA", "::$INDEX_ALLOCATION"])
@pytest.mark.skipif(os.name != "nt", reason="Windows alternate-stream syntax")
def test_windows_private_ca_stream_is_refused_before_resolution(
    tmp_path: Path, stream: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import outbound_tls as tls

    calls: list[str] = []

    def resolve_stream(self: cfg.ProjectPaths, candidate: str, **kwargs: Any) -> Path:
        calls.append(candidate)
        raise ValueError("test-only stream resolution sentinel")

    monkeypatch.setattr(cfg.ProjectPaths, "resolve", resolve_stream)
    with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        tls.resolve_ca_bundle(
            cfg.ProjectPaths(tmp_path),
            f".tmp/b3-two/.secrets{stream}/ca.pem",
            forbidden_secret_root=tmp_path / ".tmp" / "b3-one",
        )
    assert calls == []


@pytest.mark.skipif(os.name != "nt", reason="Windows long-name adapter")
def test_windows_ca_short_alias_expansion_precedes_resolution(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    from image_correction import outbound_tls as tls

    calls: list[str] = []

    class LongName:
        def __call__(self, candidate: str, buffer: Any, size: int) -> int:
            expanded = candidate.replace("SECRE~1", ".secrets")
            if buffer is None:
                return len(expanded) + 1
            buffer.value = expanded
            return len(expanded)

    # Simulate an enabled DOS alias at the native API boundary, without relying
    # on the host volume's 8.3 policy. Real junction preservation is tested above.
    monkeypatch.setattr(
        ctypes, "WinDLL", lambda *args, **kwargs: SimpleNamespace(GetLongPathNameW=LongName())
    )

    def resolve_alias(self: cfg.ProjectPaths, candidate: str, **kwargs: Any) -> Path:
        calls.append(candidate)
        return tmp_path / "tls" / "ca.pem"

    monkeypatch.setattr(cfg.ProjectPaths, "resolve", resolve_alias)
    with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
        tls.resolve_ca_bundle(
            cfg.ProjectPaths(tmp_path),
            ".tmp/b3-two/SECRE~1/ca.pem",
            forbidden_secret_root=tmp_path / ".tmp" / "b3-one",
        )
    assert calls == []


@pytest.mark.skipif(os.name != "nt", reason="Windows long-name adapter")
@pytest.mark.parametrize("failure", ["denied", "changed_size", "missing_tail"])
def test_windows_long_ca_spelling_failure_policy(
    tmp_path: Path, failure: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import ctypes

    from image_correction import outbound_tls as tls

    candidate = tmp_path / "absent" / "ca.pem"

    class LongName:
        def __call__(self, value: str, buffer: Any, size: int) -> int:
            if failure == "denied":
                ctypes.set_last_error(5)
                return 0
            if failure == "missing_tail" and Path(value) != tmp_path:
                ctypes.set_last_error(2)
                return 0
            if buffer is None:
                return len(value) + 1
            buffer.value = value
            return size if failure == "changed_size" else len(value)

    monkeypatch.setattr(
        ctypes, "WinDLL", lambda *args, **kwargs: SimpleNamespace(GetLongPathNameW=LongName())
    )
    if failure == "missing_tail":
        assert tls._windows_long_spelling(candidate) == candidate
    else:
        with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            tls._windows_long_spelling(candidate)


@pytest.mark.skipif(os.name != "nt", reason="Windows DOS short names")
def test_windows_real_private_ca_short_junction_alias_is_refused(tmp_path: Path) -> None:
    import ctypes

    from image_correction import outbound_tls as tls

    active = _root(tmp_path, "b3-one")
    other = _root(tmp_path, "b3-two")
    target = tmp_path / "tls-public"
    target.mkdir()
    (target / "ca.pem").write_bytes(pem_certificate(new_authority("short alias CA")))
    private = other / ".secrets"
    private.rmdir()
    _junction(private, target)
    try:
        get_short = ctypes.WinDLL("kernel32", use_last_error=True).GetShortPathNameW
        get_short.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
        get_short.restype = ctypes.c_uint
        size = get_short(str(private), None, 0)
        assert size > 0
        buffer = ctypes.create_unicode_buffer(size)
        assert 0 < get_short(str(private), buffer, size) < size
        short_component = Path(buffer.value).name
        if short_component.casefold() == private.name.casefold():
            pytest.skip("host volume did not generate a DOS short name for .secrets")
        configured = f".tmp/b3-two/{short_component}/ca.pem"
        assert tls._lexical_absolute_path(tmp_path, configured) == private / "ca.pem"
        with pytest.raises(tls.OutboundTlsError, match=r"^TLS CA bundle is unavailable$"):
            tls.resolve_ca_bundle(
                cfg.ProjectPaths(tmp_path), configured, forbidden_secret_root=active
            )
        raw = _profile("correction")
        raw["vision"]["tls_ca_bundle_file"] = configured
        with pytest.raises(ConfigurationError, match="loopback test CA bundle location is invalid"):
            resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    finally:
        _unjunction(private)


@pytest.mark.parametrize("prefix", ["\\\\?\\", "\\\\.\\"])
def test_windows_device_ca_path_is_refused_with_fixed_message(
    tmp_path: Path, prefix: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction.outbound_tls import OutboundTlsError, resolve_ca_bundle

    configured = prefix + str(tmp_path / ".tmp" / "b3-two" / ".secrets" / "ca.pem")
    resolution_calls: list[str] = []

    def resolve_device_path(self: cfg.ProjectPaths, candidate: str, **kwargs: Any) -> Path:
        resolution_calls.append(candidate)
        raise ValueError(f"raw path detail: {candidate}")

    monkeypatch.setattr(cfg.ProjectPaths, "resolve", resolve_device_path)
    with pytest.raises(OutboundTlsError, match=r"^TLS CA bundle is unavailable$") as error:
        resolve_ca_bundle(cfg.ProjectPaths(tmp_path), configured)
    assert str(tmp_path) not in str(error.value)
    assert resolution_calls == []


def test_private_ca_spelling_is_case_insensitive_in_test_mode() -> None:
    raw = _profile("correction")
    raw["vision"]["tls_ca_bundle_file"] = ".TMP/B3-ONE/.SeCrEtS/ca.pem"
    with pytest.raises(ValueError, match="CA bundle"):
        RuntimeSettings.model_validate(raw)


# Probe 4: listener and destination eligibility.


@pytest.mark.parametrize(
    ("host", "remote"),
    [
        ("0.0.0.0", True),
        ("::", True),
        ("192.0.2.10", True),
        ("127.0.0.2", True),
        ("localhost", False),
        ("localhost", True),
    ],
)
@pytest.mark.parametrize("kind", ["vlm", "sam3", "editor", "embedding", "knowledge", "correction"])
def test_p4_listener_binds_are_refused(tmp_path: Path, kind: str, host: str, remote: bool) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile(kind)
    listeners = {
        "vlm": lambda: [raw["vision"]["service"]],
        "sam3": lambda: [raw["segmentation"]["service"]],
        "editor": lambda: [
            raw["editor"]["local"]["service"],
            raw["editor"]["local_services"]["sdxl"]["service"],
        ],
        "embedding": lambda: [raw["embedding"]["api"]],
        "knowledge": lambda: [raw["knowledge"]["api"]],
        "correction": lambda: [raw["correction"]["service"]],
    }[kind]()
    for listener in listeners:
        listener["bind_host"] = host
        listener["allow_remote_bind"] = remote
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


def test_p4_editor_named_route_listener_alone_is_refused(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("editor")
    named = raw["editor"]["local_services"]["sdxl"]["service"]
    named["bind_host"] = "0.0.0.0"
    named["allow_remote_bind"] = True
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


@pytest.mark.parametrize(
    "url",
    [
        "https://198.51.100.7:8443/v1",
        "https://127.0.0.1.nip.io:8443/v1",
        "https://[::ffff:127.0.0.1]:8443/v1",
        "https://127.1:8443/v1",
        "https://2130706433:8443/v1",
        "https://localhost:8443/v1",
        "http://[::1]:8443/v1",
    ],
)
@pytest.mark.parametrize("field", ["vision", "segmentation", "images", "knowledge"])
def test_p4_outbound_destinations_are_refused(tmp_path: Path, url: str, field: str) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("knowledge" if field == "knowledge" else "correction")
    if field == "vision":
        set_section_url(raw["vision"], url)
    elif field == "segmentation":
        set_section_url(raw["segmentation"], url)
    elif field == "images":
        for binding in raw["editor"]["openai_images_routes"].values():
            binding["base_url"] = url
    else:
        set_section_url(raw["knowledge"]["embedding"], url)
    with pytest.raises((ValueError, ConfigurationError)):
        resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)


def test_p4_ipv6_loopback_destination_and_external_flag_semantics(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    raw = _profile("correction")
    set_section_url(raw["vision"], "https://[::1]:8443/v1")
    resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    raw["vision"]["allow_remote_endpoint"] = False
    with pytest.raises(ValueError, match="remote endpoint approval"):
        RuntimeSettings.model_validate(raw)


def test_p4_managed_vlm_child_http_remains_admitted(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    resolved = _resolved(tmp_path, "vlm")
    assert resolved.settings.vision.deployment_mode == "managed_local"
    assert resolved.settings.vision.base_url.startswith("http://127.0.0.1")


# Probe 5: outbound TLS end to end through the real Qwen factory.


def _qwen_app(expected_key: str, hits: list[str]) -> FastAPI:
    app = FastAPI()

    @app.get("/v1/models")
    def models(request: Request) -> JSONResponse:
        hits.append(request.headers.get("authorization", ""))
        if request.headers.get("authorization") != f"Bearer {expected_key}":
            return JSONResponse({"error": {"message": "unauthorized"}}, status_code=401)
        return JSONResponse({"object": "list", "data": []})

    return app


def _server_material(tmp_path: Path, name: str, authority: Any, san: str = "127.0.0.1") -> dict:
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, san)]))
        .issuer_name(authority.certificate.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=1))
        .not_valid_after(now + dt.timedelta(hours=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(san))]),
            critical=False,
        )
        .sign(authority.key, hashes.SHA256())
    )
    directory = tmp_path / "server-tls"
    directory.mkdir(exist_ok=True)
    cert = directory / f"{name}.crt"
    private = directory / f"{name}.key"
    cert.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))
    private.write_bytes(pem_key(key))
    return {"ssl_certfile": str(cert), "ssl_keyfile": str(private)}


def _qwen_client_for(tmp_path: Path, base_url: str) -> Any:
    from image_correction.qwen_client import qwen_client_from_settings

    raw = _profile("correction")
    set_section_url(raw["vision"], base_url)
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    return qwen_client_from_settings(resolved, stage="base")


@pytest.fixture
def qwen_material(tmp_path: Path) -> Any:
    _canonical(tmp_path)
    for root, value in ((tmp_path, OTHER_KEY),):
        write_owned(root, ".secrets/qwen-service.api-key", value.encode())
    scoped = _root(tmp_path, "b3-one")
    for name in ("qwen-service.api-key", "sam3-service.api-key", "editor-service.api-key"):
        write_owned(scoped, f".secrets/{name}", KEY.encode())
    authority = new_authority("probe internal CA")
    write_owned(tmp_path, "tls/internal-ca.pem", pem_certificate(authority))
    return SimpleNamespace(authority=authority, scoped=scoped)


def _sdk_client(transport: Any) -> Any:
    """The OpenAI SDK client of a one-endpoint dispatching transport (sync or async)."""

    (inner,) = transport._inner.values()
    return inner._client


def test_p5_outbound_qwen_tls_key_success_and_failures(
    tmp_path: Path, qwen_material: Any, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    caplog.set_level(logging.DEBUG)
    # Ambient proxies must not be used (trust_env=False).
    for variable in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY", "https_proxy", "all_proxy"):
        monkeypatch.setenv(variable, "http://127.0.0.1:9")
    hits: list[str] = []
    good = _server_material(tmp_path, "good", qwen_material.authority)
    with loopback_server(_qwen_app(KEY, hits), **good) as base:
        client = _qwen_client_for(tmp_path, f"{base}/v1")
        try:
            assert _sdk_client(client._transport).models.list().data == []
            assert KEY not in repr(client)
        finally:
            client.close()
    assert hits == [f"Bearer {KEY}"]

    wrong_hits: list[str] = []
    with loopback_server(_qwen_app(OTHER_KEY, wrong_hits), **good) as base:
        client = _qwen_client_for(tmp_path, f"{base}/v1")
        try:
            with pytest.raises(APIError) as caught:
                _sdk_client(client._transport).models.list()
            assert getattr(caught.value, "status_code", None) == 401
            assert KEY not in str(caught.value) and KEY not in repr(caught.value)
        finally:
            client.close()
    assert wrong_hits == [f"Bearer {KEY}"]

    other_authority = new_authority("unrelated CA")
    for name, material in (
        ("wrong_ca", _server_material(tmp_path, "wrongca", other_authority)),
        ("hostname", _server_material(tmp_path, "host", qwen_material.authority, "10.9.9.9")),
    ):
        reached: list[str] = []
        with loopback_server(_qwen_app(KEY, reached), **material) as base:
            client = _qwen_client_for(tmp_path, f"{base}/v1")
            try:
                with pytest.raises(APIError) as caught:
                    _sdk_client(client._transport).models.list()
                assert "Connection" in type(caught.value).__name__, name
                assert KEY not in str(caught.value)
            finally:
                client.close()
        assert reached == [], name

    plain: list[str] = []
    with loopback_server(_qwen_app(KEY, plain)) as base:
        client = _qwen_client_for(tmp_path, base.replace("http:", "https:") + "/v1")
        try:
            with pytest.raises(APIError):
                _sdk_client(client._transport).models.list()
        finally:
            client.close()
    assert plain == []
    for record in caplog.records:
        assert KEY not in record.getMessage()


def test_p5_outbound_redirect_is_not_followed(tmp_path: Path, qwen_material: Any) -> None:
    good = _server_material(tmp_path, "redir", qwen_material.authority)
    target_hits: list[str] = []
    with loopback_server(_qwen_app(KEY, target_hits), **good) as target:
        app = FastAPI()

        @app.get("/v1/models")
        def models() -> RedirectResponse:
            return RedirectResponse(f"{target}/v1/models", status_code=307)

        with loopback_server(app, **good) as base:
            client = _qwen_client_for(tmp_path, f"{base}/v1")
            try:
                with pytest.raises(APIError):
                    _sdk_client(client._transport).models.list()
            finally:
                client.close()
    assert target_hits == []


def test_p5_async_qwen_uses_scoped_key(tmp_path: Path, qwen_material: Any) -> None:
    from image_correction.qwen_client import async_qwen_client_from_settings

    hits: list[str] = []
    good = _server_material(tmp_path, "async", qwen_material.authority)
    with loopback_server(_qwen_app(KEY, hits), **good) as base:
        raw = _profile("correction")
        set_section_url(raw["vision"], f"{base}/v1")
        resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)

        async def run() -> None:
            client = async_qwen_client_from_settings(resolved, stage="base")
            try:
                await _sdk_client(client._async_transport).models.list()
            finally:
                await client.close()

        asyncio.run(run())
    assert hits == [f"Bearer {KEY}"]


# Probe 6: HF token and CLI acquisition paths.


@pytest.mark.parametrize("command", ["qwen", "sam3", "embedding", "editor"])
@pytest.mark.parametrize("mode", ["test_download", "test_token", "normal_null_token"])
def test_p6_cli_bootstraps_refuse_before_any_credential_or_acquisition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: str, mode: str
) -> None:
    import argparse

    from image_correction import cli

    _root(tmp_path, "b3-one")
    kind = {"qwen": "vlm", "sam3": "sam3", "embedding": "embedding", "editor": "editor"}[command]
    raw = _profile(kind)
    if mode == "normal_null_token":
        raw["loopback_test_security"] = None
        raw["model_setup"]["download_missing"] = True
        raw["model_setup"]["allow_network"] = True
        raw["model_setup"]["hf_token_file"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    touched: list[str] = []

    def forbidden(name: str) -> Any:
        def inner(*_args: Any, **_kwargs: Any) -> Any:
            touched.append(name)
            raise AssertionError(name)

        return inner

    monkeypatch.setattr(cli, "load_runtime_settings", lambda *_a, **_k: resolved)
    monkeypatch.setattr(cli, "_require_project_environment", lambda *_a, **_k: None)
    monkeypatch.setattr(cli, "SecretLoader", forbidden("SecretLoader"))
    for name in (
        "ArtifactBootstrapper",
        "bootstrap_sam3_snapshot",
        "bootstrap_qwen3_embedding_snapshot",
        "bootstrap_flux2_artifact_bundle",
        "bootstrap_sdxl_inpaint_snapshot",
        "LlamaSourceBuilder",
    ):
        if hasattr(cli, name):
            monkeypatch.setattr(cli, name, forbidden(name))
    args = argparse.Namespace(
        config=Path("configs/x.yaml"),
        project_root=tmp_path,
        download=True,
        use_hf_token=mode != "test_download",
        verify_only=False,
        build_jobs=1,
        build_timeout_seconds=60.0,
        cuda_architecture=[],
    )
    handler = {
        "qwen": cli._qwen_bootstrap,
        "sam3": cli._sam3_bootstrap,
        "embedding": cli._embedding_bootstrap,
        "editor": cli._editor_bootstrap,
    }[command]
    assert handler(args) == 2
    assert touched == []


def test_p6_direct_sam_bootstrap_refuses_null_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import sam3_artifacts
    from image_correction.sam3_artifacts import bootstrap_sam3_snapshot

    # Test double: manifest loading is offline file parsing that precedes the guard.
    monkeypatch.setattr(sam3_artifacts, "load_artifact_manifest", lambda *_a: object())
    monkeypatch.setattr(sam3_artifacts, "_validate_manifest", lambda *_a: None)
    monkeypatch.setattr(sam3_artifacts, "relocate_artifact_manifest", lambda *_a: object())
    monkeypatch.setattr(sam3_artifacts, "ArtifactBootstrapper", _never)
    raw = _profile("sam3")
    raw["loopback_test_security"] = None
    raw["model_setup"]["download_missing"] = True
    raw["model_setup"]["allow_network"] = True
    raw["model_setup"]["hf_token_file"] = None
    resolved = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)

    class NoLoader:
        def load(self, *_a: Any) -> Any:
            raise AssertionError("credential read")

    with pytest.raises(ValueError, match="token path"):
        bootstrap_sam3_snapshot(
            resolved, allow_download=True, use_hf_token=True, secret_loader=NoLoader()
        )


# Probe 7: evidence identity.


def _served(monkeypatch: pytest.MonkeyPatch, resolved: Any, report: dict) -> None:
    from image_correction import images_edit_served_evidence as served

    monkeypatch.setattr(served, "_load_report", lambda *_a: report)
    served.validate_served_report(
        project_paths=resolved.project_paths,
        evidence_path=resolved.project_paths.root / "runs" / "dummy.json",
        evidence=object(),
        editor=resolved.settings.editor,
        service_id=None,
        binding=object(),
        listener=resolved.settings.editor.local,
        credential_context=resolved,
        qualification=TEST_QUALIFICATION,
    )


def test_p7_legacy_served_identity_and_cross_mode_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from image_correction import images_edit_served_evidence as served

    _root(tmp_path, "b3-one")
    _root(tmp_path, "b3-two")
    one = _resolved(tmp_path, "editor", "b3-one")
    two = _resolved(tmp_path, "editor", "b3-two")
    identity_two = cfg.loopback_test_security_identity(two)
    report_kind = {
        "schema_version": served.MICRO_BATCH_TLS_REPORT_SCHEMA_VERSION,
        "test": served.MICRO_BATCH_REPORT_TEST,
        "listener_mode": "micro_batch",
    }
    with pytest.raises(served.ServedReportError, match="security schema"):
        _served(monkeypatch, one, {**report_kind, "loopback_test_security": identity_two})
    tampered = dict(cfg.loopback_test_security_identity(one))
    tampered["mode"] = "temporary_credentials_v2"
    with pytest.raises(served.ServedReportError, match="security schema"):
        _served(monkeypatch, one, {**report_kind, "loopback_test_security": tampered})
    raw = _profile("editor")
    raw["loopback_test_security"] = None
    normal = resolve_runtime_settings(RuntimeSettings.model_validate(raw), tmp_path)
    with pytest.raises(served.ServedReportError, match="not configured"):
        _served(
            monkeypatch,
            normal,
            {**report_kind, "loopback_test_security": cfg.loopback_test_security_identity(one)},
        )


def test_p7_identity_records_absolute_root(tmp_path: Path) -> None:
    _root(tmp_path, "b3-one")
    one = _resolved(tmp_path, "editor", "b3-one")
    identity = cfg.loopback_test_security_identity(one)
    print("IDENTITY", json.dumps(identity))
    assert Path(identity["credential_project_root"]).is_absolute()


def test_images_edit_runner_requires_a_validated_plan_before_a_process(tmp_path: Path) -> None:
    from image_correction.images_edit_qualification import (
        ImagesEditQualificationError,
        run_images_edit_qualification,
    )

    _root(tmp_path, "b3-one")
    resolved = _resolved(tmp_path, "editor")
    with pytest.raises(ImagesEditQualificationError, match="validated plan"):
        run_images_edit_qualification(
            resolved, object(), config_path=tmp_path / "configs" / "missing.yaml"
        )


# Attempt 3: CA location across every reachable outbound kind, consumer-level rechecks
# after resolution, and the typed-context requirement of the SAM and editor factories.

_PUBLIC_CA = "tls/internal-ca.pem"
_EXTERNAL_EDITOR_KEY = ".secrets/ext-editor.key"
_LOOPBACK_URL = "https://127.0.0.1:8443/v1"
# Fields an external project editor binding may keep; everything else is local-only.
_EXTERNAL_EDITOR_FIELDS = frozenset(
    {
        "deployment_mode",
        "external_protocol",
        "base_url",
        "tls_ca_bundle_file",
        "allow_remote_endpoint",
        "service_api_key_file",
        "max_image_bytes",
        "max_image_pixels",
        "max_request_body_bytes",
        "max_output_bytes",
        "max_prompt_characters",
        "max_negative_prompt_characters",
        "max_concurrent_requests",
        "request_deadline_seconds",
        "reference_evaluation_enabled",
        "reference_hard_limit",
        "reference_soft_limit",
        "reference_overflow_mode",
        "max_total_reference_pixels",
        "reference_max_aspect_error",
        # Required keys with no source default (cd343b60, 8302df56): the binding states them.
        "reference_manifest_required",
        "concurrency_mode",
        # Required for every local binding since decision 1216.
        "edit_source_orientation",
    }
)
# Every outbound binding kind that a standalone test profile can carry. The retrieval
# binding is the ninth kind in the config inventory; no standalone profile admits it.
_OUTBOUND_KINDS = (
    "vision",
    "segmentation",
    "images_routes",
    "images_shared",
    "services_route",
    "editor_local_external",
    "editor_local_services_external",
    "knowledge_embedding",
)


def _external_editor_binding(ca: str) -> dict[str, Any]:
    binding = copy.deepcopy(_profile("editor")["editor"]["local"])
    for key in list(binding):
        if key not in _EXTERNAL_EDITOR_FIELDS:
            binding[key] = None
    binding.update(
        # A strict bool (R3-PREC): an external binding keeps false and the schema refuses true.
        allow_tf32=False,
        deployment_mode="external",
        external_protocol="project_editor_v1",
        base_url=_LOOPBACK_URL,
        tls_ca_bundle_file=ca,
        service_api_key_file=_EXTERNAL_EDITOR_KEY,
        allow_remote_endpoint=True,
    )
    return binding


def _project_editor_route(ca: str) -> dict[str, Any]:
    return {
        "verify_with_diagnostic_support": False,
        "protocol": "project_editor_v1",
        "backend": "external",
        "model_id": "sdxl-inpaint-0.1",
        "base_url": _LOOPBACK_URL,
        "tls_ca_bundle_file": ca,
        "allow_remote_endpoint": True,
        "service_api_key_file": _EXTERNAL_EDITOR_KEY,
        "enabled": True,
        "production_eligible": False,
        "evaluation_only": True,
        "resource_domain": "remote-editor",
        "capability_evidence_path": "./runs/x.json",
        "capability_evidence_sha256": "a" * 64,
        "expected_backend_id": "backend-x",
        "expected_provider_id": "provider-x",
        "expected_model_revision": "rev-x",
        "expected_runtime_revision": "rev-y",
    }


def _outbound_ca_profile(kind: str, ca: str) -> dict[str, Any]:
    raw = _profile("knowledge" if kind == "knowledge_embedding" else "correction")
    routes = raw["editor"]["openai_images_routes"] if kind != "knowledge_embedding" else {}
    if kind == "vision":
        raw["vision"]["tls_ca_bundle_file"] = ca
    elif kind == "segmentation":
        raw["segmentation"]["tls_ca_bundle_file"] = ca
    elif kind == "images_routes":
        next(iter(routes.values()))["tls_ca_bundle_file"] = ca
    elif kind == "images_shared":
        shared = copy.deepcopy(next(iter(routes.values())))
        shared["tls_ca_bundle_file"] = ca
        raw["editor"]["openai_images"] = shared
    elif kind == "services_route":
        raw["editor"]["services"]["sdxl"] = _project_editor_route(ca)
    elif kind == "editor_local_external":
        raw["editor"]["local"] = _external_editor_binding(ca)
    elif kind == "editor_local_services_external":
        raw["editor"]["local_services"] = {"sdxl": _external_editor_binding(ca)}
    else:
        raw["knowledge"]["embedding"]["tls_ca_bundle_file"] = ca
    return raw


def _public_ca(tmp_path: Path, scoped: Path) -> None:
    """Write the same dummy public CA at its allowed place and into the run directory."""

    pem = pem_certificate(new_authority("public loopback CA"))
    write_owned(tmp_path, _PUBLIC_CA, pem)
    write_owned(scoped, ".secrets/internal-ca.pem", pem)


@pytest.mark.parametrize("kind", _OUTBOUND_KINDS)
@pytest.mark.parametrize("where", ["direct", "junction"])
def test_a3_ca_location_is_refused_for_every_reachable_outbound_kind(
    tmp_path: Path, kind: str, where: str
) -> None:
    scoped = _root(tmp_path, "b3-one")
    _public_ca(tmp_path, scoped)
    # Control: the same structure with a public CA resolves, so only the CA location differs.
    resolve_runtime_settings(
        RuntimeSettings.model_validate(_outbound_ca_profile(kind, _PUBLIC_CA)), tmp_path
    )
    if where == "direct":
        private = ".tmp/b3-one/.secrets/internal-ca.pem"
        with pytest.raises(ValueError, match="CA bundle"):
            RuntimeSettings.model_validate(_outbound_ca_profile(kind, private))
        return
    _junction(tmp_path / "tls-link", scoped / ".secrets")
    try:
        settings = RuntimeSettings.model_validate(
            _outbound_ca_profile(kind, "tls-link/internal-ca.pem")
        )
        with pytest.raises(ConfigurationError, match="CA bundle"):
            resolve_runtime_settings(settings, tmp_path)
    finally:
        _unjunction(tmp_path / "tls-link")


@pytest.mark.parametrize("kind", PROFILES)
def test_a3_removed_retrieval_block_is_refused_in_every_test_profile(
    tmp_path: Path, kind: str
) -> None:
    """The legacy retrieval embedding binding no longer exists, so no test profile admits it."""

    _root(tmp_path, "b3-one")
    raw = _profile(kind)
    raw["retrieval"] = {"backend": "local_semantic_index", "knowledge_path": "./data/other.jsonl"}
    # A full profile refuses the unknown key as an extra input; a service profile refuses the
    # section as unrelated before field validation.
    with pytest.raises(ValueError, match=r"Extra inputs|unrelated sections"):
        RuntimeSettings.model_validate(raw)


def _ca_consumers() -> dict[str, Callable[[Any], Any]]:
    from image_correction import correction_production, external_openai_services, knowledge_runtime
    from image_correction.editor_client import editor_client_config_from_settings
    from image_correction.qwen_client import qwen_client_config_from_settings
    from image_correction.sam3_client import sam3_client_config_from_settings

    def images(resolved: Any) -> Any:
        binding = next(iter(resolved.settings.editor.openai_images_routes.values()))
        return external_openai_services._ca_bundle(resolved, binding.tls_ca_bundle_file)

    return {
        "qwen_factory": lambda r: qwen_client_config_from_settings(r, stage="base"),
        "correction_sam_ca": lambda r: correction_production._ca_bundle(
            r, r.settings.segmentation.tls_ca_bundle_file
        ),
        "sam3_factory": lambda r: sam3_client_config_from_settings(r, authorization_value="C" * 40),
        "editor_factory": lambda r: editor_client_config_from_settings(
            r, authorization_value="C" * 40
        ),
        "images_ca": images,
        "knowledge_embedding_ca": lambda r: knowledge_runtime._external_ca_bundle(
            r, r.settings.knowledge.embedding.tls_ca_bundle_file
        ),
    }


def _consumer_profile(consumer: str, test_mode: bool) -> dict[str, Any]:
    """One profile whose every CA binding points at the same public CA path."""

    if consumer == "knowledge_embedding_ca":
        raw = _outbound_ca_profile("knowledge_embedding", _PUBLIC_CA)
    else:
        raw = _outbound_ca_profile("editor_local_external", _PUBLIC_CA)
        for binding in (raw["vision"], raw["segmentation"]):
            binding["tls_ca_bundle_file"] = _PUBLIC_CA
        for binding in raw["editor"]["openai_images_routes"].values():
            binding["tls_ca_bundle_file"] = _PUBLIC_CA
    if not test_mode:
        raw["loopback_test_security"] = None
    return raw


def _swap_public_directory_into(tmp_path: Path, private: Path) -> Path:
    """Replace the public ``tls`` directory by a junction into a private directory."""

    link = tmp_path / "tls"
    (tmp_path / "tls").rename(tmp_path / "tls-original")
    _junction(link, private)
    return link


@pytest.mark.parametrize("consumer", list(_ca_consumers()))
def test_a3_consumer_rechecks_ca_location_after_resolution_in_test_mode(
    tmp_path: Path, consumer: str
) -> None:
    """Each outbound consumer passes the active run root: a post-resolution swap is refused."""

    call = _ca_consumers()[consumer]
    scoped = _root(tmp_path, "b3-one")
    _public_ca(tmp_path, scoped)
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_consumer_profile(consumer, True)), tmp_path
    )
    call(resolved)
    link = _swap_public_directory_into(tmp_path, scoped / ".secrets")
    try:
        # Each consumer redacts the TLS error into its own configuration error type.
        with pytest.raises(Exception, match="TLS CA bundle is unavailable"):
            call(resolved)
    finally:
        _unjunction(link)


@pytest.mark.parametrize("consumer", list(_ca_consumers()))
def test_a3_consumer_rechecks_canonical_secrets_after_resolution_in_normal_mode(
    tmp_path: Path, consumer: str
) -> None:
    call = _ca_consumers()[consumer]
    _root(tmp_path, "b3-one")
    pem = pem_certificate(new_authority("public loopback CA"))
    write_owned(tmp_path, _PUBLIC_CA, pem)
    write_owned(tmp_path, ".secrets/internal-ca.pem", pem)
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_consumer_profile(consumer, False)), tmp_path
    )
    assert resolved.service_credential_root is None
    call(resolved)
    link = _swap_public_directory_into(tmp_path, tmp_path / ".secrets")
    try:
        with pytest.raises(Exception, match="TLS CA bundle is unavailable"):
            call(resolved)
    finally:
        _unjunction(link)


def _typed_or_duck(resolved: Any, variant: str) -> Any:
    fields = {"settings": resolved.settings, "project_paths": resolved.project_paths}
    if variant == "duck_with_none_root":
        fields["service_credential_root"] = None
    elif variant == "duck_with_real_root":
        fields["service_credential_root"] = resolved.service_credential_root
    return SimpleNamespace(**fields)


@pytest.mark.parametrize("consumer", list(_ca_consumers()))
@pytest.mark.parametrize(
    "variant", ["duck_without_root", "duck_with_none_root", "duck_with_real_root"]
)
def test_a3_every_ca_consumer_requires_the_typed_context_in_test_mode(
    tmp_path: Path, consumer: str, variant: str
) -> None:
    """A CA that now resolves into the run's private directory is never admitted.

    Only the typed, revalidated context may name the run root; a duck-typed object is
    refused whether it omits the root, nulls it or even carries the correct one.
    """

    call = _ca_consumers()[consumer]
    scoped = _root(tmp_path, "b3-one")
    _public_ca(tmp_path, scoped)
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_consumer_profile(consumer, True)), tmp_path
    )
    call(resolved)
    link = _swap_public_directory_into(tmp_path, scoped / ".secrets")
    try:
        with pytest.raises(ConfigurationError, match="credential context"):
            call(_typed_or_duck(resolved, variant))
    finally:
        _unjunction(link)


@pytest.mark.parametrize("consumer", list(_ca_consumers()))
def test_a3_every_ca_consumer_revalidates_replaced_settings_in_test_mode(
    tmp_path: Path, consumer: str
) -> None:
    """A typed context whose settings were replaced after resolution loses its authority."""

    call = _ca_consumers()[consumer]
    scoped = _root(tmp_path, "b3-one")
    _public_ca(tmp_path, scoped)
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_consumer_profile(consumer, True)), tmp_path
    )
    call(resolved)
    cloud = dataclasses.replace(
        resolved,
        settings=resolved.settings.model_copy(
            update={"policy": resolved.settings.policy.model_copy(update={"allow_cloud": True})}
        ),
    )
    with pytest.raises(ConfigurationError, match="credential context"):
        call(cloud)


@pytest.mark.parametrize("factory", ["sam3_factory", "editor_factory"])
def test_a3_sam_and_editor_factories_keep_normal_mode_duck_typed_contexts(
    tmp_path: Path, factory: str
) -> None:
    """Normal mode is unchanged: a context without the optional root still builds a client."""

    call = _ca_consumers()[factory]
    scoped = _root(tmp_path, "b3-one")
    _public_ca(tmp_path, scoped)
    resolved = resolve_runtime_settings(
        RuntimeSettings.model_validate(_consumer_profile(factory, False)), tmp_path
    )
    duck = SimpleNamespace(settings=resolved.settings, project_paths=resolved.project_paths)
    assert call(duck).tls_ca_bundle == tmp_path / _PUBLIC_CA
