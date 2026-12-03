"""Artifact-bound identities of the OCR readers (pinned 2026-10-15, R3-OCR-READERS O0).

Everything here is immutable approved identity, not a deployment choice: which files make
up a reader's weights, their sizes and SHA-256 digests, the library versions the reader
was exercised with, and the exact task strings the model card defines. The sizes and
digests were computed over the weights downloaded into ``models/ocr/`` and are verified
before a worker is launched.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from .config import OcrCloudReaderSettings

# Protocol-bound model identifiers, never arbitrary upstream text.
OCR_MODEL_ID_PATTERN: Final = r"^[A-Za-z0-9][A-Za-z0-9._/:-]{0,127}$"

OcrReaderName = Literal["surya", "paddleocr_vl", "vlm"]
PaddleTask = Literal["ocr", "spotting", "table", "formula", "chart", "seal"]
BoxStatus = Literal["supported", "unverified", "none"]

WIRE_VERSION: Final = "ocr-v1"
WORKER_VERSION: Final = "ocr-worker-1"

# Artifact-bound: the PaddleOCR-VL model card (README.md) task prompts, verbatim.
PADDLE_TASK_PROMPTS: Final[dict[str, str]] = {
    "ocr": "OCR:",
    "spotting": "Spotting:",
    "table": "Table Recognition:",
    "formula": "Formula Recognition:",
    "chart": "Chart Recognition:",
    "seal": "Seal Recognition:",
}
# Tasks whose answer ``ocr-v1`` turns into ``lines``; the others come back as raw ``text``.
PADDLE_LINE_TASKS: Final = frozenset({"ocr", "spotting"})


@dataclass(frozen=True, slots=True)
class ComponentPin:
    """One weight directory (relative to the profile ``weights_path``) and its files."""

    subdirectory: str
    # file name -> (size in bytes, SHA-256)
    files: tuple[tuple[str, int, str], ...]
    # Present and hash-checked, never opened by the inference path (pickle on disk).
    never_read: frozenset[str]


@dataclass(frozen=True, slots=True)
class ReaderIdentity:
    reader: str
    label: str
    # The model name a client sends and the profile ``model`` field must equal.
    model_id: str
    source: str
    revision: str
    components: tuple[ComponentPin, ...]
    # Python distribution name -> exact version the worker must report.
    runtime: tuple[tuple[str, str], ...]
    licence_name: str
    licence_source: str
    boxes: BoxStatus
    confidence: bool
    polygon: bool


_SURYA_DETECTION = ComponentPin(
    "text_detection/2025_05_07",
    (
        (
            ".gitattributes",
            1519,
            "11ad7efa24975ee4b0c3c3a38ed18737f0658a5f75a0a96787b576a78a023361",
        ),
        ("README.md", 393, "aab5b4ba5afb1d27b08f4dd6ab4900b588050b6d41a3b6ed0448105b08d87f24"),
        ("config.json", 858, "0f99d8176e3fc194966659cf6f1c52ab9ca1d573f47ba57aca55036ff5267d69"),
        ("manifest.json", 127, "f57a95d3da7d182c4ef556171115a6557455c98f847e81e59a30f37898d994c0"),
        (
            "model.safetensors",
            76930732,
            "38c3749eeb5f06fc93ed71eeee5cbd86b1945d08f8f74746bda035d41324bd3e",
        ),
        (
            "preprocessor_config.json",
            373,
            "594344843fcd54db03240194c7677b5c459e78d349e68d4a89d7d91e4fa90587",
        ),
        (
            "training_args.bin",
            5624,
            "7e605d76a38a3739d8372218370b9d5a008b8ff4299cfe61fb2a46e1fa91b525",
        ),
    ),
    frozenset({"training_args.bin"}),
)

_SURYA_RECOGNITION = ComponentPin(
    "text_recognition/2025_09_23",
    (
        (
            ".gitattributes",
            1519,
            "11ad7efa24975ee4b0c3c3a38ed18737f0658a5f75a0a96787b576a78a023361",
        ),
        ("README.md", 5174, "0336368f8274a5ed09f54cee8d56a851ecee96026d9f391a6735762c16608a60"),
        ("config.json", 51403, "71f612967b4c51fe9d1ec74c2f51639070ce3db7a73f9c1274360f1400021db6"),
        ("manifest.json", 262, "7f683384c9d18cd4b12ad52bfd05fea1c9e7814caa35a2f181a7d1c0ce793721"),
        (
            "model.safetensors",
            1438882494,
            "dd07d624d42dc1b2f6bd871777c088052635294e1637805304300bc4ec8fb3ed",
        ),
        (
            "preprocessor_config.json",
            419,
            "d164ad496629e84733225af0d7af0a71e3f0ceecfcceb7e0fd4da960c45caef9",
        ),
        (
            "processor_config.json",
            411,
            "fba86e949c27a2c02ad8c65ccd321f5d2bc2f1c451e98582debd1c2ca14c497c",
        ),
        (
            "special_tokens_map.json",
            278,
            "d3399c9cc75ffa4513f4c055673a35bbbc0317218e3c4cd25a3578944d6dbc75",
        ),
        (
            "specials.json",
            20116,
            "ca52649007ff824a61a99da32d5a237f8883807a398c870bf33dc4bf96e51b43",
        ),
        (
            "specials_dict.json",
            44510,
            "e9ef2acbf88b3998a2e4bebc1672e7f10f4ef4dfca74863ce02fac994b3e0936",
        ),
        (
            "tokenizer_config.json",
            694,
            "96af51d686a557f221d9553ecdfd7c89572a923b433fff90a1604adebf46cbaf",
        ),
        (
            "training_args.bin",
            7633,
            "e72b841abbff68eaf26ecde03b48678ef52085b5d75542d3818391f8cac43be0",
        ),
        (
            "vocab_math.json",
            20574,
            "963a928f2385cea48e29461af980dee3d319d30365088282635a6846aba9861b",
        ),
    ),
    frozenset({"training_args.bin"}),
)

_PADDLE = ComponentPin(
    "",
    (
        (
            "LICENSE",
            11376,
            "b8c4d7deccd236af023af1c88c4d4e8f0fc2f41914e0fb23a3ec9678fb5a8456",
        ),
        ("README.md", 21424, "d6c5b77a660577f6e18021defccd835bdc93a8c6538f5a479d597f3e94288abf"),
        (
            "added_tokens.json",
            25381,
            "f59f889088e0fe21c523e7cf121bb6dca3b0bb148cb7159fbb4572c74dfc5644",
        ),
        (
            "chat_template.jinja",
            1474,
            "2f27812dab7f333e471884e0c803d807f11953d5453140dfb1aaba234f872bc8",
        ),
        ("config.json", 2059, "ce7f4565f8b1db78532ad5d1b9ebe55c2139d49bd4cb04778b580a08a598f171"),
        (
            "generation_config.json",
            133,
            "a6701d78ab3b4d972307cdec3b69d4c13f46e0d5140514f50ab7d84259324b94",
        ),
        (
            "model.safetensors",
            1917255968,
            "85a479d506a11e724e7285d395c551be69f41dbc16b6342d3cacfb189aed71db",
        ),
        (
            "preprocessor_config.json",
            641,
            "111872ab1e8bb7fd040ac5087bfced7ab8f011f02139b088cba294964c3b1d0e",
        ),
        (
            "processor_config.json",
            137,
            "1568858960a9760c54431dae693a6152e601ff55cdf6d2eab97a4a99958faea0",
        ),
        (
            "special_tokens_map.json",
            1151,
            "d3a125c03103deb2acaf7730791bdbbf196f620e5a2213b664511ff9b4b25bab",
        ),
        (
            "tokenizer.json",
            11189060,
            "c8a215a59183d0d0781adc33bacd3ce6162716f7fd568fb30234a74d69803a7d",
        ),
        (
            "tokenizer.model",
            1614363,
            "34ef7db83df785924fb83d7b887b6e822a031c56e15cff40aaf9b982988180df",
        ),
        (
            "tokenizer_config.json",
            186947,
            "1f979337347cc0cb72a6282d8a23ed183539aa81a87a906f022aee2bab83c7c5",
        ),
    ),
    frozenset(),
)

_IDENTITIES: Final = (
    ReaderIdentity(
        reader="surya",
        label="Surya OCR",
        model_id="surya-ocr",
        source="surya_ocr 0.17.1 default checkpoints text_detection/2025_05_07 and "
        "text_recognition/2025_09_23 (models.datalab.to)",
        revision="surya-0.17.1",
        components=(_SURYA_DETECTION, _SURYA_RECOGNITION),
        runtime=(
            ("surya-ocr", "0.17.1"),
            ("torch", "2.14.0"),
            ("transformers", "4.57.6"),
        ),
        licence_name="GPL-3.0-or-later code, modified OpenRAIL-M weights",
        licence_source="https://github.com/datalab-to/surya/blob/master/LICENSE",
        boxes="supported",
        confidence=True,
        polygon=True,
    ),
    ReaderIdentity(
        reader="paddleocr_vl",
        label="PaddleOCR-VL 1.6",
        model_id="PaddlePaddle/PaddleOCR-VL-1.6",
        source="PaddlePaddle/PaddleOCR-VL-1.6",
        revision="c5630abae1d940eafe0697512a0325494b02ab42",
        components=(_PADDLE,),
        runtime=(("torch", "2.14.0"), ("transformers", "5.19.0")),
        licence_name="Apache-2.0",
        licence_source="https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.6/blob/"
        "c5630abae1d940eafe0697512a0325494b02ab42/LICENSE",
        boxes="unverified",
        confidence=False,
        polygon=True,
    ),
)


def reader_identity(reader: str) -> ReaderIdentity:
    for identity in _IDENTITIES:
        if identity.reader == reader:
            return identity
    raise ValueError("unsupported local OCR reader")


def identity_sha256(identity: ReaderIdentity) -> str:
    """Digest of everything that makes up the approved reader, returned with every answer."""
    canonical = json.dumps(
        {
            "reader": identity.reader,
            "model_id": identity.model_id,
            "revision": identity.revision,
            "components": [[c.subdirectory, list(c.files)] for c in identity.components],
            "runtime": list(identity.runtime),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def vlm_identity_sha256(
    *,
    model: str,
    revision: str,
    runtime: str,
    model_alias: str,
    expected_upstream_model: str,
    prompt: str,
    thinking: bool,
    temperature: float,
    max_output_tokens: int,
    coordinate_scale: float,
) -> str:
    """Digest of what decides the VLM reader's answers, returned with every answer.

    The weights belong to another service, so this binds the profile's own claim (model,
    revision, runtime, wire alias) and every value that shapes the reply. The endpoint and
    credentials are deployment, not identity, and stay out of it.
    """
    canonical = json.dumps(
        {
            "reader": "vlm",
            "model": model,
            "revision": revision,
            "runtime": runtime,
            "model_alias": model_alias,
            "expected_upstream_model": expected_upstream_model,
            "prompt": prompt,
            "thinking": thinking,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
            "coordinate_scale": coordinate_scale,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def cloud_identity_sha256(
    reader: str, model: str, revision: str, cloud: OcrCloudReaderSettings
) -> str:
    """Declared cloud OCR identity. Credentials, budgets and observed IDs are separate."""
    profile = cloud.model_dump(
        include={
            "expected_upstream_model",
            "prompt",
            "temperature",
            "max_output_tokens",
            "coordinate_scale",
        }
    )
    raw = json.dumps(
        [reader, model, revision, profile], ensure_ascii=True, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(raw.encode()).hexdigest()


def line_boxes_status(reader: str, task: str | None) -> BoxStatus:
    """What ``service-info`` may claim about geometry for one reader and task.

    Surya's polygons were verified in A0. PaddleOCR-VL ``Spotting:`` coordinates are
    parsed under the grammar seen in A0 but their scale basis is not measured against
    ground truth yet, so they stay ``unverified``; the ``OCR:`` task has no geometry. The
    VLM reader's boxes are ``unverified`` until the O4 measurement against ground truth.
    """
    if reader == "surya":
        return "supported"
    if reader == "paddleocr_vl":
        return "unverified" if task == "spotting" else "none"
    if reader in {"vlm", "gemini", "claude"}:
        return "unverified"
    raise ValueError("unsupported OCR reader")
