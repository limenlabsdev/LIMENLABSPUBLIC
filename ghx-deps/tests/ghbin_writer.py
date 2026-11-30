"""Test-only encoder: write a .ghx-shaped element tree as a binary .gh archive.

Original test code for ghx-deps. It encodes the layout the reader expects
(see ``ghxdeps.ghio_binary``) so that fixtures can be generated at test time;
it is not a general .gh writer. Round trips through this writer show that the
reader is consistent with our own reading of the format; parity with files
saved by Grasshopper is checked separately against real samples.
"""

from __future__ import annotations

import base64
import struct
import uuid
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

from ghxdeps.ghio_binary import TYPES

CODES = {name: code for code, (name, _size) in TYPES.items()}
_COMPOSITE = {
    30: ("<2i", ("X", "Y")), 31: ("<2f", ("X", "Y")), 32: ("<2i", ("W", "H")), 33: ("<2f", ("W", "H")),
    34: ("<4i", ("X", "Y", "W", "H")), 35: ("<4f", ("X", "Y", "W", "H")),
    50: ("<2d", ("X", "Y")), 51: ("<3d", ("X", "Y", "Z")), 52: ("<4d", ("X", "Y", "Z", "W")),
    60: ("<2d", ("Min", "Max")), 61: ("<4d", ("U0", "U1", "V0", "V1")),
    70: ("<6d", ("Ax", "Ay", "Az", "Bx", "By", "Bz")),
    71: ("<6d", ("Minx", "Miny", "Minz", "Maxx", "Maxy", "Maxz")),
    72: ("<9d", ("Ox", "Oy", "Oz", "Xx", "Xy", "Xz", "Yx", "Yy", "Yz")),
    80: ("<3i", ("Major", "Minor", "Revision")),
}


def length7(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n & 0x7F
        n >>= 7
        out.append(byte | (0x80 if n else 0))
        if not n:
            return bytes(out)


def string(text: str | bytes) -> bytes:
    raw = text if isinstance(text, bytes) else text.encode("utf-8")
    return length7(len(raw)) + raw


def i32(n: int) -> bytes:
    return struct.pack("<i", n)


def chunk_header(name: str, n_items: int, n_chunks: int, index: int = -1) -> bytes:
    return string(name) + i32(index) + i32(n_items) + i32(n_chunks)


def item_header(name: str, code: int, index: int = -1) -> bytes:
    return string(name) + i32(index) + i32(code)


def value(code: int, el: ET.Element) -> bytes:
    text = (el.text or "").strip()
    if code == 10:
        return string(el.text or "")
    if code in _COMPOSITE:
        fmt, names = _COMPOSITE[code]
        conv = float if fmt[-1] in "fd" else int
        return struct.pack(fmt, *(conv((el.findtext(k) or "0").strip()) for k in names))
    if code == 20 and el.find("stream") is not None and (el.find("stream").text or "").strip():
        payload = base64.b64decode("".join(el.find("stream").text.split()))   # real bytes, as in a .ghx
        return i32(len(payload)) + payload
    if code in (20, 21, 37):
        child = el.find("stream") if code != 37 else el.find("bitmap")
        n = int(child.get("length", "0")) if child is not None else 0
        return i32(n) + bytes(n * (8 if code == 21 else 1))
    if code == 1:
        return b"\x01" if text.lower() == "true" else b"\x00"
    if code == 2:
        return bytes([int(text)])
    if code == 3:
        return i32(int(text))
    if code in (4, 8):
        return struct.pack("<q", int(text))
    if code == 5:
        return struct.pack("<f", float(text))
    if code == 6:
        return struct.pack("<d", float(text))
    if code == 9:
        return uuid.UUID(text).bytes_le
    if code == 36:
        a, r, g, b = (int(x) for x in el.findtext("ARGB").split(";"))
        return bytes([b, g, r, a])
    raise ValueError(f"writer does not encode type code {code}")


def encode_chunk(el: ET.Element) -> bytes:
    items = el.find("items")
    items = items.findall("item") if items is not None else []
    chunks = el.find("chunks")
    chunks = chunks.findall("chunk") if chunks is not None else []
    out = [chunk_header(el.get("name"), len(items), len(chunks), int(el.get("index", "-1")))]
    for it in items:
        code = int(it.get("type_code") or CODES[it.get("type_name")])
        out.append(item_header(it.get("name"), code, int(it.get("index", "-1"))) + value(code, it))
    out += [encode_chunk(c) for c in chunks]
    return b"".join(out)


def deflate(data: bytes) -> bytes:
    c = zlib.compressobj(6, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def tree_to_gh(root: ET.Element) -> bytes:
    """Binary .gh bytes (raw deflate) for a .ghx-shaped tree."""
    return deflate(encode_chunk(root))


def ghx_to_gh(ghx_path, gh_path) -> Path:
    """Write ``gh_path`` from the .ghx at ``ghx_path``; returns ``gh_path``."""
    gh_path = Path(gh_path)
    gh_path.write_bytes(tree_to_gh(ET.parse(ghx_path).getroot()))
    return gh_path
