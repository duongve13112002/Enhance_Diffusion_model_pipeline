"""Small CMYK JPEG files for tests: plain, without an Adobe marker, YCCK and with an ICC profile.

Everything is synthetic and made here. Pillow writes no YCCK file and no CMYK profile, so both are
built by hand from their published layouts.
"""

from __future__ import annotations

import io
import struct

import numpy as np
from PIL import Image, ImageCms

# Stored size and one flat patch per JPEG block group. Unequal sides show an axis swap, and no
# patch repeats, so every turn and flip gives another picture.
STORED = (48, 32)
PATCH = 16
INKS = (
    ((255, 0, 0, 0), (0, 255, 0, 0), (0, 0, 255, 0)),
    ((0, 0, 0, 0), (0, 0, 0, 255), (128, 64, 0, 32)),
)
KINDS = ("adobe", "no-adobe-marker", "ycck", "icc")
# The profile of ``icc`` in other legal places before the scan: same colours as ``icc``.
PLACED_PROFILES = ("icc-late", "icc-split", "icc-out-of-order", "icc-around-frame")
BROKEN_PROFILES = (
    "cmyk-junk-icc",
    "cmyk-rgb-icc",
    "cmyk-partial-icc",
    "cmyk-repeated-icc",
    "cmyk-mixed-total-icc",
    "cmyk-zero-number-icc",
    "cmyk-short-icc",
    "cmyk-truncated-icc",
)


def ink_samples() -> np.ndarray:
    patches = np.array(INKS, np.uint8)
    return patches.repeat(PATCH, axis=0).repeat(PATCH, axis=1)


def _tag(signature: bytes, body: bytes) -> bytes:
    return signature + bytes(4) + body


def _lab8(lightness: float, a: int, b: int) -> bytes:
    return bytes((round(lightness * 2.55), a + 128, b + 128))


def cmyk_profile(paper: float = 95) -> bytes:
    """A CMYK to Lab printer profile whose inks are far from Pillow's own CMYK colours.

    Cyan ink prints green, magenta ink blue and yellow ink red, so a converter that ignores the
    profile is seen at once. ``paper`` is the Lab lightness without ink.
    """

    corners = b""
    for index in range(16):
        cyan, magenta, yellow, key = (bool(index & bit) for bit in (8, 4, 2, 1))
        if key:
            corners += _lab8(5, 0, 0)
        elif cyan + magenta + yellow == 0:
            corners += _lab8(paper, 0, 0)
        elif cyan + magenta + yellow > 1:
            corners += _lab8(30, 0, 0)
        else:
            corners += _lab8(50, *((-50, 40) if cyan else (10, -50) if magenta else (60, 40)))
    ramp = bytes(range(256))
    identity = struct.pack(">9i", 65_536, 0, 0, 0, 65_536, 0, 0, 0, 65_536)
    table = _tag(b"mft1", bytes((4, 3, 2, 0)) + identity + ramp * 4 + corners + ramp * 3)
    white = _tag(b"XYZ ", struct.pack(">3i", 63_190, 65_536, 54_061))
    text = _tag(b"text", b"test only\x00")
    name = _tag(b"desc", struct.pack(">I", 10) + b"test only\x00" + bytes(78))
    tags = {b"desc": name, b"cprt": text, b"wtpt": white, b"A2B0": table}
    offset = 128 + 4 + 12 * len(tags)
    directory, body = struct.pack(">I", len(tags)), b""
    for signature, data in tags.items():
        directory += struct.pack(">4sII", signature, offset + len(body), len(data))
        body += data + bytes(-len(data) % 4)
    header = struct.pack(
        ">I4sI4s4s4s6H4s", offset + len(body), bytes(4), 0x02400000, b"prtr", b"CMYK", b"Lab ",
        2026, 1, 1, 0, 0, 0, b"acsp",
    )  # fmt: skip
    header += bytes(68 - len(header)) + struct.pack(">3i", 63_190, 65_536, 54_061)
    return header + bytes(128 - len(header)) + directory + body


def segment(marker: int, body: bytes) -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(body) + 2) + body


def icc_segment(profile: bytes, *, index: int = 1, count: int = 1) -> bytes:
    return segment(0xE2, b"ICC_PROFILE\x00" + bytes((index, count)) + profile)


def tagged(data: bytes, orientation: int | None) -> bytes:
    """The same scan with an EXIF orientation, so a turned and an unturned file share samples."""

    if orientation is None:
        return data
    exif = Image.Exif()
    exif[274] = orientation
    return data[:2] + segment(0xE1, exif.tobytes()) + data[2:]


def _saved(samples: np.ndarray) -> bytes:
    with Image.frombytes("CMYK", STORED, samples.tobytes()) as picture, io.BytesIO() as output:
        picture.save(output, format="JPEG", quality=100)
        return output.getvalue()


def _adobe_marker(data: bytes) -> int:
    at = data.index(b"\xff\xee\x00\x0eAdobe")
    assert data[at + 15] == 0  # Transform 0: the samples are CMYK.
    return at


def _with_parts(data: bytes, *, early: bytes = b"", late: bytes = b"") -> bytes:
    """Segments put before every other one (``early``) or between frame header and scan."""

    scan = data.index(b"\xff\xda")
    assert data.index(b"\xff\xc0") < scan
    return data[:2] + early + data[2:scan] + late + data[scan:]


def app2_jpeg(payloads: tuple[bytes, ...], place: str, orientation: int) -> bytes:
    """The ``INKS`` picture with these APP2 payloads before, after or around the frame header."""

    parts = [segment(0xE2, payload) for payload in payloads]
    cut = {"before": len(parts), "around": 1, "after": 0}[place]
    early, late = b"".join(parts[:cut]), b"".join(parts[cut:])
    return tagged(_with_parts(_saved(ink_samples()), early=early, late=late), orientation)


def malformed_profiles() -> dict[str, tuple[bytes, ...]]:
    """APP2 payloads that start with the reserved ICC name but are no well-formed profile."""

    name, whole = b"ICC_PROFILE", cmyk_profile()
    cut = len(whole) // 2
    valid = name + b"\x00\x01\x01" + whole
    first = name + b"\x00\x01\x02" + whole[:cut]
    return {
        "no-nul-bare": (name,),
        "no-nul-whole-profile": (name + b"\x01\x01" + whole,),
        "other-byte-for-nul": (name + b" \x01\x01" + whole,),
        "ends-after-nul": (name + b"\x00",),
        "ends-after-number": (name + b"\x00\x01",),
        "number-zero": (name + b"\x00\x00\x01" + whole,),
        "number-above-count": (name + b"\x00\x02\x01" + whole,),
        "count-zero": (name + b"\x00\x01\x00" + whole,),
        "counts-differ": (first, name + b"\x00\x02\x03" + whole[cut:]),
        "second-part-no-nul": (first, name + b"\x02\x02" + whole[cut:]),
        "second-part-other-byte": (first, name + b" \x02\x02" + whole[cut:]),
        "whole-profile-and-bare-name": (valid, name),
        "whole-profile-and-short-part": (valid, name + b"\x00"),
    }


def unrelated_app2() -> dict[str, bytes]:
    """APP2 payloads of other formats, and some that only resemble the reserved ICC name."""

    header = b"\x00\x01\x01" + cmyk_profile()
    # An MP index that names one picture: two IFD entries, then the 16-byte entry of that picture.
    index = struct.pack(">2sHIH", b"MM", 42, 8, 2)
    index += struct.pack(">HHII", 0xB001, 4, 1, 1) + struct.pack(">HHII", 0xB002, 7, 16, 38)
    index += bytes(4) + struct.pack(">IIIHH", 0x030000, 0, 0, 0, 0)
    return {
        "multi-picture": b"MPF\x00" + index,
        "flash-pix": b"FPXR\x00\x00" + bytes(8),
        "other-letter-case": b"icc_profile" + header,
        "name-not-first": b" ICC_PROFILE" + header,
        "no-data": b"",
    }


def flat_white_jpeg(orientation: int) -> bytes:
    """No ink on white paper, with the whole profile after the frame header."""

    data = _saved(np.zeros_like(ink_samples()))
    return tagged(_with_parts(data, late=icc_segment(cmyk_profile(paper=100))), orientation)


def _profile_parts(kind: str) -> dict[str, bytes]:
    """Where the segments of one profile kind stand in the file."""

    profile = cmyk_profile()
    cut = len(profile) // 2
    first = icc_segment(profile[:cut], index=1, count=2)
    second = icc_segment(profile[cut:], index=2, count=2)
    match kind:
        case "icc":
            return {"early": icc_segment(profile)}
        case "icc-late":  # After the frame header, where Pillow joins no profile.
            return {"late": icc_segment(profile)}
        case "icc-split":
            return {"early": first + second}
        case "icc-out-of-order":
            return {"late": second + first}
        case "icc-around-frame":
            return {"early": second, "late": first}
        case "cmyk-junk-icc":
            return {"early": icc_segment(b"not a profile")}
        case "cmyk-rgb-icc":
            srgb = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
            return {"early": icc_segment(srgb)}
        case "cmyk-partial-icc":
            return {"early": first}
        case "cmyk-repeated-icc":
            # Part 2 twice and no part 3. Pillow joins all three, and lcms ignores the surplus.
            again = icc_segment(profile[cut:], index=2, count=3)
            return {"early": icc_segment(profile[:cut], index=1, count=3) + again + again}
        case "cmyk-mixed-total-icc":
            return {"early": first + icc_segment(profile[cut:], index=2, count=3)}
        case "cmyk-zero-number-icc":
            return {"early": icc_segment(profile, index=0)}
        case "cmyk-short-icc":  # Ends before the number. Before the frame, Pillow opens no file.
            return {"late": segment(0xE2, b"ICC_PROFILE\x00")}
    assert kind == "cmyk-truncated-icc"
    return {"early": icc_segment(profile[:cut])}


def cmyk_jpeg(kind: str, orientation: int | None = None) -> bytes:
    """The ``INKS`` picture as one kind of 4-layer JPEG, or with a profile no reader can apply."""

    inks = ink_samples()
    if kind == "ycck":
        # Pillow writes each sample inverted. YCCK stores the inverted inks' YCbCr form and K.
        with Image.fromarray(inks[..., :3], "RGB") as rgb, rgb.convert("YCbCr") as converted:
            inks[..., :3] = 255 - np.asarray(converted)
        data = bytearray(_saved(inks))
        data[_adobe_marker(data) + 15] = 2
        return tagged(bytes(data), orientation)
    data = _saved(inks)
    if kind == "no-adobe-marker":
        at = _adobe_marker(data)
        data = data[:at] + data[at + 16 :]
    elif kind != "adobe":
        data = _with_parts(data, **_profile_parts(kind))
    return tagged(data, orientation)
