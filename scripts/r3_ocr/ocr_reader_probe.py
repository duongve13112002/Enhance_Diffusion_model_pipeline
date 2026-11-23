"""Reader-venv probes of the OCR workers (R3-OCR-READERS O4; R-261 T7, R-262).

Runs inside ``.venv-ocr-paddle`` as ``python -B -s -P ocr_reader_probe.py <probe> <plan.json>
<result.json>``. It is launched only by ``ocr_live_round.py probe``, after the shared GPU
preflight and while that driver holds the host GPU lease; it imports neither
``image_correction`` nor FastAPI. The worker modules are loaded by path from the source tree
the driver names, so a probe exercises the same ``PaddleAdapter`` and ``prepare_device`` code
the service runs. A probe records a failure as data (``error``) instead of crashing.

Probes:

``memory_cap``
    Windows/Linux behaviour of ``torch.cuda.set_per_process_memory_fraction`` (the worker's cap):
    blocks are allocated until the first out-of-memory error, which must come at the cap, and
    ``prepare_device`` must refuse a cap above the board and a cap that does not fit the free
    memory (``resource_unavailable``).
``paddle``
    One model load, then per image the single-sequence answer (as the service runs it), the
    processor grid (the size the coordinates are relative to), and the same answers with
    ``use_cache`` off; batched ``generate`` (left padded) per requested batch size, text equality
    against the single answers, wall time and peak allocator memory.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import time
import traceback
from pathlib import Path
from typing import Any

MIB = 1024 * 1024


def load_module(source: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, source / f"{name}.py")
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def worker_core(source: Path) -> Any:
    load_module(source, "ocr_worker_wire")
    load_module(source, "wait_limits")
    return load_module(source, "ocr_worker_core")


def memory_cap(plan: dict[str, Any]) -> dict[str, Any]:
    import torch

    gpu = plan["init"]["gpu_id"]
    cap = plan["init"]["cap_bytes"]
    block = plan["block_bytes"]
    free, total = torch.cuda.mem_get_info(gpu)
    out: dict[str, Any] = {
        "torch": torch.__version__,
        "cuda": torch.version.cuda,
        "device": torch.cuda.get_device_name(gpu),
        "total_bytes": total,
        "free_bytes_before": free,
        "cap_bytes": cap,
        "block_bytes": block,
    }
    core = worker_core(Path(plan["source"]))
    torch.cuda.set_device(gpu)
    try:
        out["prepare_device"] = core.prepare_device(plan["init"])
    except Exception as error:
        out["prepare_device"] = {
            "error": type(error).__name__,
            "code": getattr(error, "code", None),
        }
    held: list[Any] = []
    failure: str | None = None
    try:
        # The first failure must come at the cap, not at the board's free memory.
        for _ in range(total // block + 2):
            held.append(torch.empty(block, dtype=torch.uint8, device=f"cuda:{gpu}"))
    except torch.OutOfMemoryError as error:
        failure = str(error).splitlines()[0][:300]
    out["blocks_before_first_oom"] = len(held)
    out["allocated_before_first_oom_bytes"] = int(torch.cuda.memory_allocated(gpu))
    out["max_allocated_bytes"] = int(torch.cuda.max_memory_allocated(gpu))
    out["oom_message"] = failure
    out["cap_enforced"] = failure is not None and len(held) * block <= cap
    held.clear()
    torch.cuda.empty_cache()
    refusals: dict[str, Any] = {}
    for label, factor_cap in (
        ("cap_above_board", total + block),
        ("cap_plus_reserve_above_free", max(free - plan["init"]["reserve_bytes"] + block, 1)),
    ):
        probe = {**plan["init"], "cap_bytes": factor_cap}
        try:
            refusals[label] = {"unexpectedly_accepted": core.prepare_device(probe)}
        except Exception as error:
            refusals[label] = {"error": type(error).__name__, "code": getattr(error, "code", None)}
    out["refusals"] = refusals
    # Reset the fraction the refusals may have touched before the process ends.
    torch.cuda.set_per_process_memory_fraction(1.0, gpu)
    return out


def _png(path: str) -> Any:
    from PIL import Image

    with Image.open(path) as opened:
        return opened.convert("RGB")


def _single(adapter: Any, image: Any, use_cache: bool) -> dict[str, Any]:
    adapter._settings = {**adapter._settings, "use_cache": use_cache}
    torch = adapter._torch
    if adapter._cuda:
        torch.cuda.synchronize(adapter._gpu)
        torch.cuda.reset_peak_memory_stats(adapter._gpu)
    started = time.perf_counter()
    answer: dict[str, Any] = adapter._answer(image)
    if adapter._cuda:
        torch.cuda.synchronize(adapter._gpu)
        answer["peak_allocated_bytes"] = int(torch.cuda.max_memory_allocated(adapter._gpu))
    answer["seconds"] = round(time.perf_counter() - started, 3)
    return answer


def _grid(adapter: Any, image: Any) -> dict[str, Any]:
    """The processor's resize of one image (what ``<|LOC_n|>`` is relative to, to be measured)."""
    prepared = adapter._prepare(image)
    settings = adapter._settings
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image", "image": prepared},
                # Model task protocol, verbatim: ocr_worker_paddle.PROMPTS["spotting"].
                {"type": "text", "text": "Spotting:"},
            ],
        }
    ]
    size = {"shortest_edge": settings["min_pixels"], "longest_edge": settings["max_pixels"]}
    inputs = adapter._processor.apply_chat_template(
        messages,
        add_generation_prompt=True,
        tokenize=True,
        return_dict=True,
        return_tensors="pt",
        processor_kwargs={"images_kwargs": {"size": size}},
    )
    grid = inputs["image_grid_thw"][0].tolist()
    return {
        "image_size": list(image.size),
        "sent_size": list(prepared.size),
        "grid_thw": grid,
        "prompt_tokens": int(inputs["input_ids"].shape[-1]),
    }


def _batched(adapter: Any, images: list[Any], size: int) -> dict[str, Any]:
    """Left-padded batched ``generate`` over the same prompts; texts are decoded per row."""
    torch = adapter._torch
    settings = adapter._settings
    conversations = [
        [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": adapter._prepare(image)},
                    # Model task protocol, verbatim: ocr_worker_paddle.PROMPTS["spotting"].
                    {"type": "text", "text": "Spotting:"},
                ],
            }
        ]
        for image in images[:size]
    ]
    limits = {"shortest_edge": settings["min_pixels"], "longest_edge": settings["max_pixels"]}
    tokenizer = adapter._processor.tokenizer
    previous = tokenizer.padding_side
    tokenizer.padding_side = "left"
    try:
        inputs = adapter._processor.apply_chat_template(
            conversations,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            padding=True,
            processor_kwargs={"images_kwargs": {"size": limits}},
        ).to(adapter._model.device)
        width = inputs["input_ids"].shape[-1]
        if adapter._cuda:
            torch.cuda.synchronize(adapter._gpu)
            torch.cuda.reset_peak_memory_stats(adapter._gpu)
        started = time.perf_counter()
        with torch.inference_mode():
            output = adapter._model.generate(
                **inputs,
                max_new_tokens=settings["max_new_tokens"],
                max_time=settings["max_time_seconds"],
                do_sample=settings["do_sample"],
                use_cache=settings["use_cache"],
            )
        if adapter._cuda:
            torch.cuda.synchronize(adapter._gpu)
        seconds = time.perf_counter() - started
        texts = [
            adapter._processor.decode(row[width:], skip_special_tokens=False) for row in output
        ]
        peak = int(torch.cuda.max_memory_allocated(adapter._gpu)) if adapter._cuda else 0
    finally:
        tokenizer.padding_side = previous
    return {
        "batch_size": len(conversations),
        "seconds": round(seconds, 3),
        "texts": texts,
        "peak_allocated_bytes": peak,
    }


def _normal(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def paddle(plan: dict[str, Any]) -> dict[str, Any]:
    core = worker_core(Path(plan["source"]))
    module = load_module(Path(plan["source"]), "ocr_worker_paddle")
    started = time.perf_counter()
    device = core.prepare_device(plan["init"])
    adapter = module.PaddleAdapter(plan["init"])
    out: dict[str, Any] = {
        "device": device,
        "load_seconds": round(time.perf_counter() - started, 3),
        "allocated_after_load_bytes": adapter.report()["allocated_bytes"],
        "settings": plan["init"]["settings"],
        "images": [],
        "batches": [],
    }
    images = [(item["id"], _png(item["path"])) for item in plan["images"]]
    singles: dict[str, str] = {}
    for image_id, image in images:
        row: dict[str, Any] = {"id": image_id, "grid": _grid(adapter, image)}
        on = _single(adapter, image, True)
        row["cache_on"] = on
        singles[image_id] = on["text"]
        if plan["check_cache_off"]:
            off = _single(adapter, image, False)
            row["cache_off"] = off
            row["cache_text_equal"] = off["text"] == on["text"]
        adapter._settings = {
            **adapter._settings,
            "use_cache": plan["init"]["settings"]["use_cache"],
        }
        out["images"].append(row)
    for size in plan["batch_sizes"]:
        try:
            result = _batched(adapter, [image for _id, image in images], size)
            result["ids"] = [image_id for image_id, _image in images[:size]]
            result["equal_to_single"] = [
                _normal(text) == _normal(singles[image_id])
                for text, image_id in zip(result["texts"], result["ids"], strict=True)
            ]
            out["batches"].append(result)
        except Exception as error:
            out["batches"].append(
                {"batch_size": size, "error": f"{type(error).__name__}: {str(error)[:300]}"}
            )
    out["peak_allocated_bytes"] = max(
        [row["cache_on"].get("peak_allocated_bytes", 0) for row in out["images"]] or [0]
    )
    adapter.close()
    return out


PROBES = {"memory_cap": memory_cap, "paddle": paddle}


def main(argv: list[str]) -> int:
    if len(argv) != 4 or argv[1] not in PROBES:
        print(f"usage: ocr_reader_probe.py {{{'|'.join(PROBES)}}} <plan.json> <result.json>")
        return 2
    plan = json.loads(Path(argv[2]).read_text(encoding="utf-8"))
    result: dict[str, Any]
    try:
        result = {"probe": argv[1], "result": PROBES[argv[1]](plan), "error": None}
    except Exception as error:
        result = {
            "probe": argv[1],
            "result": None,
            "error": f"{type(error).__name__}: {str(error)[:500]}",
            "trace": traceback.format_exc()[-2000:],
        }
    Path(argv[3]).write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if result["error"] is None else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
