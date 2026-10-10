"""Fresh CPU precision controls; no fixture supplies a production baseline."""

from __future__ import annotations

import faulthandler
import inspect
import json
import os
import sys
from pathlib import Path

import torch

import image_correction
from image_correction import resources as r

faulthandler.enable()
assert (
    Path(image_correction.__file__).resolve().parent
    == (Path(os.environ["PYTHONPATH"]) / "image_correction").resolve()
)
case, policy = sys.argv[1:3]
enabled = policy == "true"
if case == "unowned":
    try:
        with r.torch_tf32_scope(torch, enabled):
            raise AssertionError("unowned body entered")
    except r.TorchPrecisionError as error:
        assert error.code == "unsupported_precision_baseline"
    else:
        raise AssertionError("unowned process admitted")
else:
    marker = r.initialize_owned_torch_precision((enabled,), "cli", torch=torch)
    assert (
        marker is not None and marker["policy"] is enabled and marker["process_id"] == os.getpid()
    )
    if case == "second":
        before = r._precision_snapshot(torch)
        try:
            r.initialize_owned_torch_precision((not enabled,), "cli", torch=torch)
        except r.TorchPrecisionError:
            assert r._precision_snapshot(torch) == before
        else:
            raise AssertionError("second policy admitted")
    elif case == "unobservable_overlap":
        if not enabled:
            torch.set_float32_matmul_precision("high")
        before = r._precision_snapshot(torch)
        with r.torch_tf32_scope(torch, enabled):
            entered = False
            if enabled:
                try:
                    with r.torch_tf32_scope(torch, enabled):
                        entered = True
                except r.TorchPrecisionError as error:
                    assert "overlapping" in str(error)
                else:
                    raise AssertionError("unobservable second baseline admitted")
                assert not entered
            else:
                with r.torch_tf32_scope(torch, enabled):
                    entered = True
                assert entered  # The actual false/high getter remains readable.
            assert r._TF32_USERS == 1
        assert r._precision_snapshot(torch) == before
    elif case == "legacy":
        if enabled:
            torch.set_float32_matmul_precision("medium")
        baseline = r._precision_snapshot(torch)
        try:
            with r.torch_tf32_scope(torch, enabled):
                torch.backends.cuda.matmul.allow_tf32 = enabled
        except RuntimeError:
            assert enabled  # Medium state changes its legacy getter despite identical selectors.
            assert r._TF32_USERS == 0 and not r._TF32_LEASES
        else:
            assert not enabled
            assert r._precision_snapshot(torch) == baseline
    elif case.startswith("interrupt"):
        function, needle, occurrence = sys.argv[3:]
        target_function = (
            r.torch_tf32_scope.__wrapped__ if function == "scope" else r._finish_precision_lease
        )
        lines, first = inspect.getsourcelines(target_function)
        targets = [first + index for index, line in enumerate(lines) if line.strip() == needle]
        target = targets[int(occurrence)]
        before = r._precision_snapshot(torch)
        fired = False

        def interrupt(frame, event, arg):
            global fired
            if (
                event == "line"
                and frame.f_code is target_function.__code__
                and frame.f_lineno == target
            ):
                fired = True
                sys.settrace(None)
                raise KeyboardInterrupt("single test-owned interrupt")
            return interrupt

        sys.settrace(interrupt)
        try:
            with r.torch_tf32_scope(torch, enabled):
                pass
        except KeyboardInterrupt:
            pass
        finally:
            sys.settrace(None)
        assert fired, (function, needle, occurrence)
        assert r._precision_snapshot(torch) == before
        assert r._TF32_USERS == 0 and not r._TF32_LEASES and r._TF32_BASELINE is None
        with r.torch_tf32_scope(torch, enabled):
            pass
    else:
        before = r._precision_snapshot(torch)
        with r.torch_tf32_scope(torch, enabled) as evidence:
            assert evidence == r.configured_tf32(enabled)
        assert r._precision_snapshot(torch) == before
        assert r.initialize_owned_torch_precision((enabled,), "cli", torch=torch) == marker
print(json.dumps({"case": case, "policy": enabled, "ok": True}))
