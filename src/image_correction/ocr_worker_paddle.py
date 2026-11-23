"""PaddleOCR-VL 1.6 reader worker; runs in ``.venv-ocr-paddle`` as ``python -B -s -P <file>``.

Usage: ``ocr_worker_paddle.py <generation> <frame_limit>``; the ``init`` frame carries the
rest. The model is loaded with ``AutoModelForImageTextToText`` from the verified local
snapshot only. Images of a batch are decoded one after another (single-sequence greedy
generation, as measured in A0); capacity grows with workers and replicas, not batch size.
The answer is returned raw, special tokens included, so the front parses the Spotting
grammar with the same tested code for every reader.
"""

from __future__ import annotations

import gc
import importlib.util
import sys
from pathlib import Path
from typing import Any


def _load(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
    if spec is None or spec.loader is None:
        raise ImportError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


wire = _load("ocr_worker_wire")
_load("wait_limits")
core = _load("ocr_worker_core")

# Artifact-bound: the model card's task prompts, verbatim (same table as ocr_identity).
PROMPTS = {
    "ocr": "OCR:",
    "spotting": "Spotting:",
    "table": "Table Recognition:",
    "formula": "Formula Recognition:",
    "chart": "Chart Recognition:",
    "seal": "Seal Recognition:",
}
# Artifact-bound: the model card's Spotting preprocessing doubles small images.
UPSCALE_FACTOR = 2


class PaddleAdapter:
    def __init__(self, config: dict[str, Any]) -> None:
        settings = config["settings"]
        if len(config["weights"]) != 1 or settings["task"] not in PROMPTS:
            raise core.WorkerFailure("setup_refused", "paddle needs one snapshot and a task")
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        dtype = {"float32": torch.float32, "bfloat16": torch.bfloat16}.get(config["dtype"])
        if dtype is None:
            raise core.WorkerFailure("precision_unsupported", "dtype is not supported")
        snapshot = config["weights"][0]
        self._torch = torch
        self._settings = settings
        self._cuda = config["device"] == "cuda"
        self._gpu = config["gpu_id"]
        device = f"cuda:{self._gpu}" if self._cuda else "cpu"
        loader: Any = AutoModelForImageTextToText
        model = loader.from_pretrained(
            snapshot,
            dtype=dtype,
            attn_implementation=config["attention"],
            local_files_only=True,
        )
        self._model = model.to(device).eval()
        processor_loader: Any = AutoProcessor
        self._processor = processor_loader.from_pretrained(snapshot, local_files_only=True)
        self._eos = self._model.generation_config.eos_token_id

    def report(self) -> dict[str, Any]:
        if not self._cuda:
            return {"allocated_bytes": 0}
        return {"allocated_bytes": int(self._torch.cuda.memory_allocated(self._gpu))}

    def _prepare(self, image: Any) -> Any:
        from PIL import Image

        threshold = self._settings["spotting_upscale_threshold"]
        if (
            self._settings["task"] == "spotting"
            and threshold > 0
            and image.size[0] < threshold
            and image.size[1] < threshold
        ):
            size = (image.size[0] * UPSCALE_FACTOR, image.size[1] * UPSCALE_FACTOR)
            return image.resize(size, Image.Resampling.LANCZOS)
        return image

    def _answer(self, image: Any) -> dict[str, Any]:
        settings = self._settings
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": self._prepare(image)},
                    {"type": "text", "text": PROMPTS[settings["task"]]},
                ],
            }
        ]
        size = {
            "shortest_edge": settings["min_pixels"],
            "longest_edge": settings["max_pixels"],
        }
        inputs = self._processor.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            processor_kwargs={"images_kwargs": {"size": size}},
        ).to(self._model.device)
        prompt_length = inputs["input_ids"].shape[-1]
        with self._torch.inference_mode():
            output = self._model.generate(
                **inputs,
                max_new_tokens=settings["max_new_tokens"],
                max_time=settings["max_time_seconds"],
                do_sample=settings["do_sample"],
                use_cache=settings["use_cache"],
            )
        generated = output[0][prompt_length:]
        count = int(generated.shape[-1])
        last = int(generated[-1]) if count else None
        if last is not None and last == self._eos:
            stop = "eos"
        elif count >= settings["max_new_tokens"]:
            stop = "token_limit"
        else:
            stop = "time_limit"
        text = self._processor.decode(generated, skip_special_tokens=False)
        return {"text": text, "stop": stop, "generated_tokens": count}

    def run(self, images: list[Any]) -> list[dict[str, Any]]:
        return [self._answer(image) for image in images]

    def close(self) -> None:
        self._model = None
        self._processor = None
        gc.collect()


if __name__ == "__main__":
    sys.exit(core.serve(PaddleAdapter, sys.argv))
