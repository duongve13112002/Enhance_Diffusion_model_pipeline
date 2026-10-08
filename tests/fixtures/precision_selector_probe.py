"""Fresh CPU selector probe, adapted from both R3-PREC delta reviewers."""

from __future__ import annotations

import asyncio
import faulthandler
import json
import os
import sys
import threading
from pathlib import Path

import torch

import image_correction
from image_correction.resources import initialize_owned_torch_precision, torch_tf32_scope

faulthandler.enable()
assert (
    Path(image_correction.__file__).resolve().parent
    == (Path(os.environ["PYTHONPATH"]) / "image_correction").resolve()
)


def state() -> dict[str, object]:
    selectors = {
        "global": torch.backends,
        "cuda_matmul": torch.backends.cuda.matmul,
        "mkldnn": torch.backends.mkldnn,
        "mkldnn_matmul": torch.backends.mkldnn.matmul,
        "mkldnn_conv": torch.backends.mkldnn.conv,
        "mkldnn_rnn": torch.backends.mkldnn.rnn,
        "cudnn": torch.backends.cudnn,
        "cudnn_conv": torch.backends.cudnn.conv,
        "cudnn_rnn": torch.backends.cudnn.rnn,
    }
    output: dict[str, object] = {key: value.fp32_precision for key, value in selectors.items()}
    for key, getter in {
        "legacy": torch.get_float32_matmul_precision,
        "cuda_flag": lambda: torch.backends.cuda.matmul.allow_tf32,
        "cudnn_flag": lambda: torch.backends.cudnn.allow_tf32,
    }.items():
        try:
            output[key] = getter()
        except RuntimeError:
            output[key] = "legacy_getter_refused"
    return output


case, policy, exit_kind = sys.argv[1:]
enabled = policy == "true"
initialize_owned_torch_precision((enabled,), "cli", torch=torch)
if case in ("highest", "high", "medium"):
    torch.set_float32_matmul_precision(case)
elif case == "explicit_ieee":
    torch.backends.cuda.matmul.fp32_precision = "ieee"
elif case == "parent":
    torch.backends.fp32_precision = "tf32"
elif case == "cuda_all":
    torch.backends.cudnn.fp32_precision = "tf32" if enabled else "ieee"
elif case == "cpu_bf16":
    torch.backends.mkldnn.matmul.fp32_precision = "bf16"
elif case == "split_cudnn":
    torch.backends.cudnn.conv.fp32_precision = "tf32"
    torch.backends.cudnn.rnn.fp32_precision = "ieee"
before = state()
evidence = None
inside = None
outcome = "ok"
errors: list[str] = []
thread = None
leave = None
try:
    if exit_kind != "control":
        with torch_tf32_scope(torch, enabled) as evidence:
            inside = state()
            if exit_kind == "nested":
                with torch_tf32_scope(torch, enabled):
                    assert state() == inside
            elif exit_kind == "concurrent":
                entered = threading.Event()
                leave = threading.Event()

                def worker() -> None:
                    try:
                        with torch_tf32_scope(torch, enabled):
                            entered.set()
                            assert leave.wait(30)
                    except BaseException as error:
                        errors.append(type(error).__name__)
                        entered.set()

                thread = threading.Thread(target=worker)
                thread.start()
                assert entered.wait(30)
            elif exit_kind == "cancel":
                raise asyncio.CancelledError("test-owned cancellation")
            elif exit_kind == "error":
                raise ValueError("test-owned exception")
except BaseException as error:
    outcome = type(error).__name__
finally:
    if thread is not None:
        # Main lease has exited; the worker now owns the final restoration.
        try:
            if not errors:
                assert state()["cuda_matmul"] == ("tf32" if enabled else "ieee")
        finally:
            assert leave is not None
            leave.set()
            thread.join(30)
        assert not thread.is_alive()
        assert not errors or (enabled and errors == ["TorchPrecisionError"]), errors
after = state()
torch.backends.fp32_precision = "ieee"
later_ieee = state()
torch.backends.fp32_precision = "tf32"
later = state()
print(
    json.dumps(
        {
            "before": before,
            "inside": inside,
            "evidence": evidence,
            "after": after,
            "later": later,
            "later_ieee": later_ieee,
            "outcome": outcome,
            "concurrency_refused": bool(errors),
        }
    )
)
