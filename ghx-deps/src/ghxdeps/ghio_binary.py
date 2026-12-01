"""Read a binary Grasshopper ``.gh`` archive into the same element tree as a ``.ghx``.

Best-effort reader written from the public ``GH_Types`` type-code list and from
byte-level observation of openly published files. It does not use or contain
GH_IO and is not affiliated with Robert McNeel & Associates.

Layout as observed (all integers little-endian):

- the file is one raw deflate stream (no zlib or gzip header);
- string: length as a 7-bit variable-length integer (at most 5 bytes), then UTF-8;
- chunk: name (string), index (int32, -1 = none), item count (int32),
  chunk count (int32), then the items, then the sub-chunks;
- item: name (string), index (int32, -1 = none), type code (int32), value.

The tree returned by :func:`read_gh_tree` has the ``.ghx`` shape
(``<Archive name="Root"><items count=".."><item name=".." type_name=".."
type_code="..">value</item>...</items><chunks count=".."><chunk name="..">...``)
so ``manifest.read_manifest`` reads both formats with the same code.

Hostile input: every length and count is checked against the bytes that are left,
inflation stops at a size limit, nesting depth and node totals are capped, and
any failure raises :class:`GhBinaryError`. A file is either read completely or
not at all; there is no partial result. Byte arrays, bitmaps and nested cluster
archives are never interpreted (only their length is kept), with one exception:
a ``ClusterDocument`` byte array is itself a raw-deflate archive of the same layout
(one cluster's inner definition). :func:`open_clusters` opens those with the same
reader and the same :class:`Limits`; the nesting depth, the total inflated bytes and
the total item/chunk count are shared across all nesting levels, and any cluster that
cannot be read raises :class:`GhBinaryError` (never a silent partial result). No code
is executed.
"""

from __future__ import annotations

import base64
import binascii
import codecs
import re
import struct
import uuid
import xml.etree.ElementTree as ET
import zlib
from dataclasses import dataclass
from pathlib import Path

READER = {"name": "ghio-binary", "version": 1, "best_effort": True}
SEEN_ARCHIVE_VERSIONS = ("0.2.",)   # ArchiveVersion prefixes seen in testing
MIB = 1024 * 1024
MIN_ITEM_BYTES = 10    # name length byte + index + type code + 1-byte value
MIN_CHUNK_BYTES = 13   # name length byte + index + item count + chunk count
CLUSTER_ITEM = "ClusterDocument"


class GhBinaryError(Exception):
    """The file could not be read completely as a binary .gh. Message is user-facing
    and built from fixed templates (offsets, counts, type codes), never file content."""


@dataclass(frozen=True)
class Limits:
    max_file_bytes: int = 256 * MIB
    max_inflated_bytes: int = 256 * MIB
    max_depth: int = 64
    max_items_per_chunk: int = 1_000_000
    max_chunks_per_chunk: int = 1_000_000
    max_total_nodes: int = 1_000_000
    inflate_step_bytes: int = 1 * MIB
    max_cluster_depth: int = 16        # clusters inside clusters; the top-level definition is depth 0
    max_clusters: int = 10_000         # cluster archives opened in one file, all levels together


class _Budget:
    """Totals shared by a file and every cluster archive nested in it."""

    def __init__(self) -> None:
        self.inflated = 0
        self.nodes = 0
        self.clusters = 0


# Type code -> (type_name, value size in bytes, or None when length-prefixed).
# Codes and names: the public GH_Types enumeration. Sizes: observed, or from the
# public description of the value type for codes not seen in sample files.
TYPES: dict[int, tuple[str, int | None]] = {
    1: ("gh_bool", 1), 2: ("gh_byte", 1), 3: ("gh_int32", 4), 4: ("gh_int64", 8),
    5: ("gh_single", 4), 6: ("gh_double", 8), 7: ("gh_decimal", 16), 8: ("gh_date", 8),
    9: ("gh_guid", 16), 10: ("gh_string", None),
    20: ("gh_bytearray", None), 21: ("gh_doublearray", None),
    30: ("gh_drawing_point", 8), 31: ("gh_drawing_pointf", 8), 32: ("gh_drawing_size", 8),
    33: ("gh_drawing_sizef", 8), 34: ("gh_drawing_rectangle", 16), 35: ("gh_drawing_rectanglef", 16),
    36: ("gh_drawing_color", 4), 37: ("gh_drawing_bitmap", None),
    50: ("gh_point2d", 16), 51: ("gh_point3d", 24), 52: ("gh_point4d", 32),
    60: ("gh_interval1d", 16), 61: ("gh_interval2d", 32),
    70: ("gh_line", 48), 71: ("gh_boundingbox", 48), 72: ("gh_plane", 72),
    80: ("gh_version", 12),
}

# Composite values: (struct format, child element names). Text forms follow .ghx files
# where observed (point, pointf, rectangle(f), point3d); the others are best guesses.
_COMPOSITE = {
    30: ("<2i", ("X", "Y")), 31: ("<2f", ("X", "Y")),
    32: ("<2i", ("W", "H")), 33: ("<2f", ("W", "H")),
    34: ("<4i", ("X", "Y", "W", "H")), 35: ("<4f", ("X", "Y", "W", "H")),
    50: ("<2d", ("X", "Y")), 51: ("<3d", ("X", "Y", "Z")), 52: ("<4d", ("X", "Y", "Z", "W")),
    60: ("<2d", ("Min", "Max")), 61: ("<4d", ("U0", "U1", "V0", "V1")),
    70: ("<6d", ("Ax", "Ay", "Az", "Bx", "By", "Bz")),
    71: ("<6d", ("Minx", "Miny", "Minz", "Maxx", "Maxy", "Maxz")),
    72: ("<9d", ("Ox", "Oy", "Oz", "Xx", "Xy", "Xz", "Yx", "Yy", "Yz")),
    80: ("<3i", ("Major", "Minor", "Revision")),
}
_STREAM_TAG = {20: "stream", 21: "stream", 37: "bitmap"}
_CONTROL = {c: "?" for c in range(32) if c not in (9, 10, 13)}
_I32, _I32x2, _I32x3 = struct.Struct("<i"), struct.Struct("<2i"), struct.Struct("<3i")
_CONTROL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f]")


def detect_format(head: bytes, suffix: str = "") -> str:
    """'xml', 'zip' or 'binary' from the first bytes of a file ('' for an empty file).

    Text (a BOM, or no control bytes other than tab/CR/LF in the first 1 KiB) goes
    to the XML parser, which reports anything that is not XML; everything else is
    treated as a binary .gh. A deflate stream can start with the byte '<', so the
    check looks at control bytes rather than at the first character. A short
    control-free head that does not start with '<' is tried as binary when it is
    not UTF-8 or the file is named .gh (the suffix is only a tie-breaker).
    """
    if not head:
        return ""
    if head.startswith((b"PK\x03\x04", b"PK\x05\x06")):
        return "zip"
    if head.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return "xml"
    if any(b < 32 and b not in (9, 10, 13) for b in head[:1024]):
        return "binary"
    if head.lstrip(b" \t\r\n").startswith(b"<"):
        return "xml"
    if suffix.lower() == ".gh":
        return "binary"
    try:
        codecs.getincrementaldecoder("utf-8")().decode(head[:1024], final=False)
    except UnicodeDecodeError:
        return "binary"
    return "xml"


def _inflate(raw: bytes, limits: Limits, warnings: list[str], budget: _Budget | None = None) -> bytearray:
    budget = budget or _Budget()
    d = zlib.decompressobj(-15)
    out = bytearray()
    data = raw
    try:
        while not d.eof:
            piece = d.decompress(data, limits.inflate_step_bytes)
            if budget.inflated + len(out) + len(piece) > limits.max_inflated_bytes:
                raise GhBinaryError(f"it inflates to more than {limits.max_inflated_bytes} bytes, "
                                    "the reader's limit (all cluster archives in the file count together)")
            out += piece
            data = d.unconsumed_tail
            if not piece and not data:
                break
    except zlib.error:
        raise GhBinaryError("it is not a raw-deflate stream (decompression failed)") from None
    if not d.eof:
        raise GhBinaryError("the compressed stream is truncated")
    if d.unused_data:
        warnings.append(f"{len(d.unused_data)} byte(s) after the end of the compressed stream were ignored.")
    budget.inflated += len(out)
    return out


def _number(value: float, single: bool = False) -> str:
    """Shortest text that reads back as the same value, in the .ghx style ('100', '0.5', '1E-05')."""
    if value != value or value in (float("inf"), float("-inf")):
        return {"nan": "NaN", "inf": "Infinity", "-inf": "-Infinity"}[repr(value)]
    if single:
        for digits in range(1, 10):
            text = f"{value:.{digits}g}"
            if struct.unpack("<f", struct.pack("<f", float(text)))[0] == value:
                break
        text = repr(float(text))
    else:
        text = repr(value)
    if "e" in text:
        mant, exp = text.split("e")
        sign = "-" if exp.startswith("-") else "+"
        text = f"{mant}E{sign}{exp.lstrip('+-').rjust(2, '0')}"
    elif text.endswith(".0"):
        text = text[:-2]
    return "0" if text == "-0" else text


def _decimal(b: bytes) -> str:
    lo, mid, hi, flags = struct.unpack("<4i", b)
    mag = (hi & 0xFFFFFFFF) << 64 | (mid & 0xFFFFFFFF) << 32 | (lo & 0xFFFFFFFF)
    scale = (flags >> 16) & 0xFF
    digits = str(mag).rjust(scale + 1, "0")
    text = f"{digits[:-scale]}.{digits[-scale:]}" if scale else digits
    return ("-" if flags < 0 and mag else "") + text


class _Reader:
    def __init__(self, data: bytearray, limits: Limits, budget: _Budget | None = None):
        self.data, self.end, self.pos, self.limits = data, len(data), 0, limits
        self.budget = budget or _Budget()
        self.bad_utf8 = self.control_chars = False
        # (item, raw-deflate bytes); bytes is None for a ClusterDocument item that is not a byte array
        self.cluster_payloads: list[tuple[ET.Element, bytes | None]] = []

    def left(self) -> int:
        return self.end - self.pos

    def _short(self, n: int):
        raise GhBinaryError(f"a value at offset {self.pos} runs past the end of the data "
                            "(the file may be truncated or damaged)")

    def take(self, n: int) -> bytes:
        if n < 0 or n > self.end - self.pos:
            self._short(n)
        b = bytes(self.data[self.pos:self.pos + n])
        self.pos += n
        return b

    def ints(self, fmt: struct.Struct) -> tuple:
        if self.end - self.pos < fmt.size:
            self._short(fmt.size)
        v = fmt.unpack_from(self.data, self.pos)
        self.pos += fmt.size
        return v

    def i32(self) -> int:
        return self.ints(_I32)[0]

    def length7(self) -> int:
        if self.pos < self.end and self.data[self.pos] < 0x80:   # common case: one byte
            self.pos += 1
            return self.data[self.pos - 1]
        start, n = self.pos, 0
        for shift in range(0, 35, 7):
            byte = self.take(1)[0]
            n |= (byte & 0x7F) << shift
            if not byte & 0x80:
                if n > 0x7FFFFFFF:
                    break
                return n
        raise GhBinaryError(f"invalid string length at offset {start}")

    def string(self) -> str:
        start = self.pos
        n = self.length7()
        if n > self.end - self.pos:
            raise GhBinaryError(f"a string at offset {start} is longer than the data left")
        raw = self.data[self.pos:self.pos + n]
        self.pos += n
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            self.bad_utf8 = True
            text = raw.decode("utf-8", errors="replace")
        if "\r" in text:   # line ends as an XML reader reports them for a .ghx
            text = text.replace("\r\n", "\n").replace("\r", "\n")
        if _CONTROL_RE.search(text):
            self.control_chars = True
            text = text.translate(_CONTROL)
        return text

    def _check_count(self, what: str, n: int, limit: int, min_size: int, at: int) -> None:
        if n < 0:
            raise GhBinaryError(f"negative {what} count at offset {at}")
        if n > limit:
            raise GhBinaryError(f"{what} count {n} at offset {at} is over the reader's limit of {limit}")
        if n * min_size > self.left():
            raise GhBinaryError(f"{what} count {n} at offset {at} does not fit in the data left")

    def chunk(self, depth: int, tag: str = "chunk") -> ET.Element:
        if depth > self.limits.max_depth:
            raise GhBinaryError(f"chunks are nested more than {self.limits.max_depth} levels deep")
        el = ET.Element(tag, name=self.string())
        at = self.pos + 4
        index, n_items, n_chunks = self.ints(_I32x3)
        if index != -1:
            el.set("index", str(index))
        self._check_count("item", n_items, self.limits.max_items_per_chunk, MIN_ITEM_BYTES, at)
        self._check_count("chunk", n_chunks, self.limits.max_chunks_per_chunk, MIN_CHUNK_BYTES, at + 4)
        if n_items * MIN_ITEM_BYTES + n_chunks * MIN_CHUNK_BYTES > self.left():
            raise GhBinaryError(f"the item and chunk counts at offset {at} do not fit in the data left")
        self.budget.nodes += n_items + n_chunks
        if self.budget.nodes > self.limits.max_total_nodes:
            raise GhBinaryError(f"the archive has more than {self.limits.max_total_nodes} items and chunks, "
                                "the reader's limit (all cluster archives in the file count together)")
        if n_items:
            items = ET.SubElement(el, "items", count=str(n_items))
            for _ in range(n_items):
                items.append(self.item())
        if n_chunks:
            chunks = ET.SubElement(el, "chunks", count=str(n_chunks))
            for _ in range(n_chunks):
                chunks.append(self.chunk(depth + 1))
        return el

    def item(self) -> ET.Element:
        name = self.string()
        at = self.pos + 4
        index, code = self.ints(_I32x2)
        if code not in TYPES:
            raise GhBinaryError(f"unknown item type code {code} at offset {at}")
        type_name, size = TYPES[code]
        if index == -1:
            el = ET.Element("item", {"name": name, "type_name": type_name, "type_code": str(code)})
        else:
            el = ET.Element("item", {"name": name, "index": str(index), "type_name": type_name,
                                     "type_code": str(code)})
        if code == 10:
            el.text = self.string()
        elif size is None:
            self._array(code, el, keep=(code == 20 and name == CLUSTER_ITEM))
        else:
            self._fixed(code, self.take(size), el)
        if name == CLUSTER_ITEM and code != 20:   # never skipped silently: open_clusters() rejects it
            self.cluster_payloads.append((el, None))
        return el

    def _array(self, code: int, el: ET.Element, keep: bool = False) -> None:
        at = self.pos
        n = self.i32()
        width = 8 if code == 21 else 1
        if n < 0 or n * width > self.left():
            raise GhBinaryError(f"array length {n} at offset {at} does not fit in the data left")
        if keep:                       # a cluster's inner archive: opened later by open_clusters()
            self.cluster_payloads.append((el, bytes(self.data[self.pos:self.pos + n])))
        self.pos += n * width          # all other payloads are skipped, never interpreted
        ET.SubElement(el, _STREAM_TAG[code], length=str(n))

    @staticmethod
    def _fixed(code: int, b: bytes, el: ET.Element) -> None:
        if code in _COMPOSITE:
            fmt, names = _COMPOSITE[code]
            single = fmt.endswith("f")
            for k, v in zip(names, struct.unpack(fmt, b)):
                ET.SubElement(el, k).text = _number(v, single) if isinstance(v, float) else str(v)
        elif code == 1:
            el.text = "true" if b[0] else "false"
        elif code == 2:
            el.text = str(b[0])
        elif code == 3:
            el.text = str(struct.unpack("<i", b)[0])
        elif code in (4, 8):
            el.text = str(struct.unpack("<q", b)[0])
        elif code == 5:
            el.text = _number(struct.unpack("<f", b)[0], single=True)
        elif code == 6:
            el.text = _number(struct.unpack("<d", b)[0])
        elif code == 7:
            el.text = _decimal(b)
        elif code == 9:
            el.text = str(uuid.UUID(bytes_le=b))
        elif code == 36:
            blue, green, red, alpha = b
            ET.SubElement(el, "ARGB").text = f"{alpha};{red};{green};{blue}"
        else:  # pragma: no cover - every fixed-size code is handled above
            raise GhBinaryError(f"unhandled item type code {code}")


def _parse(raw: bytes, limits: Limits, budget: _Budget, tag: str = "Archive"):
    warnings: list[str] = []
    data = _inflate(raw, limits, warnings, budget)
    reader = _Reader(data, limits, budget)
    root = reader.chunk(0, tag)
    if reader.pos != reader.end:
        warnings.append(f"{reader.end - reader.pos} byte(s) after the end of the archive were ignored.")
    if reader.bad_utf8:
        warnings.append("Some text was not valid UTF-8; invalid bytes were replaced.")
    if reader.control_chars:
        warnings.append("Some text contained control characters; they were replaced with '?'.")
    version = root.find("items/item[@name='ArchiveVersion']")
    if version is not None:
        text = ".".join(version.findtext(k) or "" for k in ("Major", "Minor", "Revision"))
        if not text.startswith(SEEN_ARCHIVE_VERSIONS):
            warnings.append(f"Archive version {text} was not seen in testing; the result may be incomplete.")
    return root, warnings, reader.cluster_payloads


def open_clusters(root: ET.Element, pending, *, limits: Limits = Limits(), budget: _Budget | None = None,
                  warnings: list[str] | None = None) -> int:
    """Open the cluster archives of ``pending`` (and the ones inside them) into ``root``.

    ``pending`` is a list of ``(item element, raw-deflate bytes)`` for ``ClusterDocument`` items;
    ``None`` instead of bytes marks an item with a type code other than the byte array (20), which
    is an error, so a cluster is never skipped silently.
    Each opened archive is attached to its item as ``<cluster depth="N" bytes="B">`` holding the
    inner archive's root element (named ``Document``), so a cluster's contents have the same
    shape as a definition's. Works through a queue, not recursion, so nesting costs no stack.
    Returns the number of cluster archives opened. Raises :class:`GhBinaryError` for the first
    cluster that cannot be read; the message names its position, never file content.
    """
    budget = budget or _Budget()
    warnings = warnings if warnings is not None else []
    queue = [(item, payload, 1) for item, payload in pending]
    opened = 0
    while queue:
        item, payload, depth = queue.pop(0)
        where = f"cluster {opened + 1} (nesting level {depth})"
        if depth > limits.max_cluster_depth:
            raise GhBinaryError(f"{where} is nested deeper than the reader's limit of "
                                f"{limits.max_cluster_depth} cluster levels")
        if payload is None:
            raise GhBinaryError(f"{where} could not be read: its ClusterDocument item has a type code "
                                f"that is not the byte-array type code 20")
        budget.clusters += 1
        if budget.clusters > limits.max_clusters:
            raise GhBinaryError(f"the file has more than {limits.max_clusters} cluster archives, the reader's limit")
        try:
            sub, sub_warnings, inner = _parse(payload, limits, budget, "Document")
        except GhBinaryError as exc:
            raise GhBinaryError(f"{where} could not be read: {exc}") from None
        warnings += [f"{where}: {w}" for w in sub_warnings]
        holder = ET.SubElement(item, "cluster", depth=str(depth), bytes=str(len(payload)))
        holder.append(sub)
        opened += 1
        queue.extend((i, p, depth + 1) for i, p in inner)
    return opened


def _decode_stream(item: ET.Element) -> bytes:
    """Bytes of a ``.ghx`` byte-array item (base64 text in a ``<stream>`` child)."""
    stream = item.find("stream")
    if stream is None:
        raise GhBinaryError("its ClusterDocument item has no <stream> data")
    text = "".join((stream.text or "").split())
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise GhBinaryError("a ClusterDocument stream in the XML is not valid base64") from None


def open_xml_clusters(root: ET.Element, *, limits: Limits = Limits(), warnings: list[str] | None = None) -> int:
    """Open the ``ClusterDocument`` streams of a ``.ghx`` tree (base64 of the same raw-deflate archive).

    Every item named ``ClusterDocument`` is a cluster: one without a ``type_code`` is read as the
    byte array (code 20) it must be, and one with another type code or without a ``<stream>`` raises
    :class:`GhBinaryError` naming its position, so a cluster is never skipped silently.
    """
    pending = []
    for position, item in enumerate((i for i in root.iter("item") if i.get("name") == CLUSTER_ITEM), 1):
        where = f"cluster {position} (nesting level 1)"
        if item.get("type_code", "20") != "20":
            raise GhBinaryError(f"{where} could not be read: its ClusterDocument item has a type code "
                                f"that is not the byte-array type code 20")
        try:
            pending.append((item, _decode_stream(item)))
        except GhBinaryError as exc:
            raise GhBinaryError(f"{where} could not be read: {exc}") from None
    return open_clusters(root, pending, limits=limits, warnings=warnings)


def parse_gh_bytes(raw: bytes, *, limits: Limits = Limits(), clusters: bool = True) -> tuple[ET.Element, list[str]]:
    """Parse the bytes of a binary .gh; returns (root ``Archive`` element, warnings).

    With ``clusters`` (the default) every ``ClusterDocument`` is opened too (see
    :func:`open_clusters`); one that cannot be read raises :class:`GhBinaryError`.
    """
    budget = _Budget()
    root, warnings, pending = _parse(raw, limits, budget)
    if clusters and pending:
        open_clusters(root, pending, limits=limits, budget=budget, warnings=warnings)
    return root, warnings


def read_gh_tree(path: str | Path, *, limits: Limits = Limits(), clusters: bool = True) -> tuple[ET.Element, list[str]]:
    """Read a binary .gh file; returns (root ``Archive`` element, warnings).

    Raises :class:`GhBinaryError` if the file cannot be read completely, and
    ``OSError`` (e.g. ``FileNotFoundError``) for file-system problems.
    """
    p = Path(path)
    size = p.stat().st_size
    if size > limits.max_file_bytes:
        raise GhBinaryError(f"the file is {size} bytes, over the reader's limit of {limits.max_file_bytes}")
    with open(p, "rb") as fh:
        raw = fh.read(limits.max_file_bytes + 1)
    if len(raw) > limits.max_file_bytes:
        raise GhBinaryError(f"the file is over the reader's limit of {limits.max_file_bytes} bytes")
    if not raw:
        raise GhBinaryError("the file is empty")
    return parse_gh_bytes(raw, limits=limits, clusters=clusters)
