"""Exact-state precision redesign: isolated CPU probes and labelled selector doubles."""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from functools import cache
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import yaml
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from image_correction.config import ConfigurationError, UniqueKeySafeLoader, load_runtime_settings
from image_correction.editor_contracts import TorchExecutionPrecision
from image_correction.resources import configured_tf32, torch_tf32_scope
from image_correction.sam3_contracts import SamProvenance
from tests.support.precision import precision_backends

ROOT = Path(__file__).resolve().parents[2]


@cache
def probe(case: str, enabled: bool, exit_kind: str) -> dict[str, Any]:
    env = os.environ.copy()
    env["PYTHONPATH"] = (ROOT / "src").as_posix()
    for key in ("TORCH_ALLOW_TF32_CUBLAS_OVERRIDE", "NVIDIA_TF32_OVERRIDE"):
        env.pop(key, None)
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-s",
            "-X",
            "faulthandler",
            str(ROOT / "tests/fixtures/precision_selector_probe.py"),
            case,
            str(enabled).lower(),
            exit_kind,
        ],
        env=env,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return json.loads(result.stdout)  # type: ignore[no-any-return]


@pytest.mark.parametrize(
    "case", ["default", "inherited", "explicit_ieee", "highest", "high", "medium", "cpu_bf16"]
)
@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("exit_kind", ["normal", "cancel"])
def test_fresh_process_exact_restore_and_later_global_control(
    case: str, enabled: bool, exit_kind: str
) -> None:
    result = probe(case, enabled, exit_kind)
    control = probe(case, enabled, "control")
    refused = case == "cpu_bf16"  # Its legacy mode is unobservable; exact capture refuses.
    assert result["outcome"] == (
        "TorchPrecisionError"
        if refused
        else "CancelledError"
        if exit_kind == "cancel"
        else "ValueError"
        if exit_kind == "error"
        else "ok"
    )
    assert result["before"] == result["after"] == control["before"]
    assert result["later"] == control["later"]
    assert result["later_ieee"] == control["later_ieee"]
    if refused:
        assert result["inside"] is None
    else:
        assert result["evidence"] == configured_tf32(enabled)
        assert result["inside"]["cuda_matmul"] == ("tf32" if enabled else "ieee")
        for key in ("mkldnn", "mkldnn_matmul", "mkldnn_conv", "mkldnn_rnn"):
            assert result["inside"][key] == result["before"][key]


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("exit_kind", ["error", "nested", "concurrent"])
def test_fresh_process_exception_nested_and_last_concurrent_user(
    enabled: bool, exit_kind: str
) -> None:
    result = probe("inherited", enabled, exit_kind)
    control = probe("inherited", enabled, "control")
    assert result["outcome"] == (
        "ValueError"
        if exit_kind == "error"
        else "TorchPrecisionError"
        if enabled and exit_kind == "nested"
        else "ok"
    )
    if exit_kind == "concurrent":
        assert result["concurrency_refused"] is enabled
    assert result["before"] == result["after"] == control["before"]
    assert result["later"] == control["later"]
    assert result["later_ieee"] == control["later_ieee"]


@pytest.mark.parametrize("case", ["parent", "cuda_all", "split_cudnn"])
@pytest.mark.parametrize("enabled", [False, True])
def test_uncapturable_baseline_refuses_before_mutation(case: str, enabled: bool) -> None:
    result = probe(case, enabled, "normal")
    assert result["outcome"] == "RuntimeError"
    assert result["inside"] is None
    assert result["after"] == result["before"]


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("selector", ["cuda", "cpu", "cudnn", "parent"])
@pytest.mark.parametrize("cancel", [False, True])
def test_selector_drift_refuses_even_on_cancellation(
    enabled: bool, selector: str, cancel: bool
) -> None:
    torch = SimpleNamespace(backends=precision_backends(enabled))
    target = {
        "cuda": torch.backends.cuda.matmul,
        "cpu": torch.backends.mkldnn.matmul,
        "cudnn": torch.backends.cudnn.conv,
        "parent": torch.backends,
    }[selector]
    with pytest.raises(RuntimeError, match=r"changed|restore"), torch_tf32_scope(torch, enabled):
        target.fp32_precision = "ieee" if enabled else "tf32"
        if cancel:
            raise asyncio.CancelledError()
    assert torch.backends.cuda.matmul.fp32_precision == "none"
    # Foreign drift is refused, not overwritten outside the declared write set.
    if selector != "cuda":
        assert target.fp32_precision == ("ieee" if enabled else "tf32")


@pytest.mark.parametrize("enabled", [False, True])
def test_same_policy_admission_refuses_existing_cpu_drift(enabled: bool) -> None:
    torch = SimpleNamespace(backends=precision_backends(enabled))
    with pytest.raises(RuntimeError), torch_tf32_scope(torch, enabled):
        torch.backends.mkldnn.conv.fp32_precision = "bf16"
        entered = False
        with pytest.raises(RuntimeError), torch_tf32_scope(torch, enabled):
            entered = True
        assert not entered


def test_missing_selector_refuses_without_mutation() -> None:
    torch = SimpleNamespace(backends=precision_backends())
    del torch.backends.mkldnn.rnn
    with pytest.raises(RuntimeError, match="capture"), torch_tf32_scope(torch, False):
        pytest.fail("missing selector admitted")
    assert torch.backends.cuda.matmul.fp32_precision == "none"


def test_no_backend_read_occurs_after_counting_an_unpublished_lease() -> None:
    import image_correction.resources as resources

    class Cudnn:
        fp32_precision = "none"
        conv = SimpleNamespace(fp32_precision="none")
        rnn = SimpleNamespace(fp32_precision="none")
        yielded = False

        @property
        def allow_tf32(self) -> bool:
            if resources._TF32_USERS and not self.yielded:
                raise RuntimeError("test-owned getter failure before publication")
            return False

    torch = SimpleNamespace(backends=precision_backends())
    torch.backends.cudnn = Cudnn()
    try:
        with torch_tf32_scope(torch, False):
            torch.backends.cudnn.yielded = True
        assert resources._TF32_USERS == 0
        assert torch.backends.cuda.matmul.fp32_precision == "none"
    finally:
        # Keep the regression's reverted-code probe from leaking its own faulty lease.
        resources._TF32_USERS = 0
        resources._TF32_BASELINE = None
        resources._TF32_POLICY = None
        resources._TF32_TORCH = None


def test_restore_readback_detects_ignored_setter() -> None:
    class Fault:
        value = "none"

        @property
        def fp32_precision(self) -> str:
            return self.value

        @fp32_precision.setter
        def fp32_precision(self, value: str) -> None:
            if value != "none":
                self.value = value

    torch = SimpleNamespace(backends=precision_backends())
    torch.backends.cuda.matmul = Fault()
    with pytest.raises(RuntimeError, match="restore"), torch_tf32_scope(torch, False):
        pass


@pytest.mark.parametrize("error", [RuntimeError("metadata failure"), asyncio.CancelledError()])
def test_evidence_construction_failure_rolls_back_before_admission(
    monkeypatch: pytest.MonkeyPatch, error: BaseException
) -> None:
    import image_correction.resources as resources

    torch = SimpleNamespace(backends=precision_backends())

    def fail(_policy: bool) -> dict[str, bool]:
        raise error

    monkeypatch.setattr(resources, "configured_tf32", fail)
    with pytest.raises(type(error)), torch_tf32_scope(torch, False):
        pytest.fail("failed metadata construction admitted compute")
    assert torch.backends.cuda.matmul.fp32_precision == "none"
    assert resources._TF32_USERS == 0
    assert resources._TF32_BASELINE is None


def candidate(tf32: dict[str, bool]) -> TorchExecutionPrecision:
    return TorchExecutionPrecision(
        compute_dtype="float32", stored_dtypes=("float32",), weights_cast=False, tf32=tf32
    )


def sam(tf32: dict[str, bool]) -> SamProvenance:
    return SamProvenance(
        model_revision="3c879f39826c281e95690f02c7821c4de09afae7",
        transformers_version="5.17.0",
        device="cpu",
        dtype="float32",
        tf32=tf32,
    )


@pytest.mark.parametrize("factory", [candidate, sam])
@pytest.mark.parametrize("enabled", [False, True])
def test_precision_evidence_requires_selectors_and_untouched_cpu(
    factory: Any, enabled: bool
) -> None:
    valid = configured_tf32(enabled)
    assert factory(valid).tf32 == valid
    for key in valid:
        missing = dict(valid)
        del missing[key]
        with pytest.raises(ValidationError):
            factory(missing)
        with pytest.raises(ValidationError):
            factory({**valid, key: not valid[key]})
    with pytest.raises(ValidationError):
        factory({**valid, "unknown_selector": False})


@given(st.dictionaries(st.text(max_size=30), st.booleans(), max_size=8))
def test_precision_evidence_closed_allowlist(observed: dict[str, bool]) -> None:
    if observed in (configured_tf32(False), configured_tf32(True)):
        assert candidate(observed).tf32 == observed
        assert sam(observed).tf32 == observed
    else:
        with pytest.raises(ValidationError):
            candidate(observed)
        with pytest.raises(ValidationError):
            sam(observed)


@pytest.mark.parametrize(
    "text",
    [
        "local:\n  <<: &b {? [k] : 1}\n",
        "local:\n  <<: &b {? {k: v} : 1}\n",
        "base: &b {key: value}\nlocal: {<<: *b, ? [bad, key]: value}",
        "base: &b {key: value}\nlocal:\n  <<: *b\n  ? {bad: key}\n  : value",
        "base: &b {key: value}\nlocal: {<<: *b, ? !!str dtype: float32, ? [x]: y}",
    ],
)
def test_unhashable_merged_key_is_configuration_error(tmp_path: Path, text: str) -> None:
    (tmp_path / "configs").mkdir()
    path = tmp_path / "configs/invalid.yaml"
    path.write_text(text, encoding="utf-8")
    with pytest.raises(ConfigurationError, match="configuration could not be loaded") as failure:
        load_runtime_settings(path, tmp_path)
    assert isinstance(failure.value.__cause__, yaml.constructor.ConstructorError)


@pytest.mark.parametrize("key", ["host", "timeout_seconds", "max_workers", "seed"])
@pytest.mark.parametrize("style", ["physical", "anchor", "alias"])
def test_nonprecision_physical_duplicates_refuse(key: str, style: str) -> None:
    text = f"{key}: 1\n{key}: 2"
    if style != "physical":
        text = f"base: &b {{{key}: 1, {key}: 2}}\nlocal: " + (
            "*b" if style == "alias" else "{<<: *b}"
        )
    with pytest.raises(yaml.constructor.ConstructorError, match="duplicate"):
        yaml.load(text, Loader=UniqueKeySafeLoader)


@given(
    st.sampled_from(["host", "timeout_seconds", "max_workers", "seed"]),
    st.integers(),
    st.integers(),
)
def test_unrelated_merge_override_remains_supported(key: str, old: int, new: int) -> None:
    text = f"base: &b {{{key}: {old}}}\nlocal: {{<<: *b, {key}: {new}}}"
    assert yaml.load(text, Loader=UniqueKeySafeLoader)["local"][key] == new
