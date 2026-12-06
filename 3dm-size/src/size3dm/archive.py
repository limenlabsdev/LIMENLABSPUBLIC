"""Chunk-level scanner for Rhino .3dm archives (archive version 50 and later).

A .3dm file is a header followed by a sequence of chunks.  Every chunk starts
with a 4-byte type code and an 8-byte length (little endian).  A "short"
chunk (top type-code bit set) stores its value in the length field and has no
body.  For a long chunk the length counts the bytes after the length field,
including a trailing 4-byte CRC when the type code has the CRC bit set.

This module only walks that framing.  It reads chunk headers and a few
fixed-size fields (object id, layer index, user-data application id) with
seek+read, never the geometry, so memory use does not grow with file size.
It does not check CRCs and does not decode geometry.
"""
from __future__ import annotations

import heapq
import os
import struct
import uuid
from dataclasses import dataclass, field

from . import names

MAGIC = b"3D Geometry File Format "
HEADER_LEN = 32
CHUNK_HEAD = 12  # 4-byte type code + 8-byte length
MIN_VERSION = 50
TESTED_MAX_VERSION = 90
MAX_ERRORS = 20
MAX_GROUPS = 10_000

_SHORT = 0x80000000
_CRC = 0x8000
_TABLE_MASK = 0xF0000000
_TABLE = 0x10000000

TC_EOF = 0x00007FFF
TC_ENDOFTABLE = 0xFFFFFFFF
TC_OBJECT_TABLE = 0x10000013
TC_USER_TABLE = 0x10000017
TC_OBJECT_RECORD = 0x20008070
TC_OBJECT_TYPE = 0x82000071
TC_OBJECT_ATTRS = 0x02008072
TC_OBJECT_ATTRS_UD = 0x02000073
TC_OBJECT_HISTORY = 0x02008074
TC_CLASS = 0x00027FFA
TC_CLASS_DATA = 0x0002FFFC
TC_CLASS_UD = 0x00027FFD
TC_CLASS_UD_HEADER = 0x0002FFF9
TC_USER_UUID = 0x20008080
TC_USER_RECORD = 0x20000081

_USERDATA_HEADER_MIN = 16 + 16 + 4 + 128 + 16  # class id, userdata id, copy count, xform, application id
_APP_ID_OFFSET = 16 + 16 + 4 + 128

PART_KEYS = ("geometry", "geometry_user_data", "attributes", "attributes_user_data", "history", "other")


class SizeError(Exception):
    """The file cannot be scanned at all (not a .3dm, unsupported, unreadable)."""


class _Framing(Exception):
    pass


@dataclass
class _Chunk:
    tc: int
    value: int
    pos: int
    body: int  # first byte after type code and length
    end: int  # first byte after the whole chunk (CRC included)

    @property
    def size(self) -> int:
        return self.end - self.pos

    @property
    def short(self) -> bool:
        return bool(self.tc & _SHORT)

    @property
    def payload_end(self) -> int:
        """End of the children area: CRC bytes are not children."""
        if not self.short and self.tc & _CRC and self.end - self.body >= 4:
            return self.end - 4
        return self.end


def _read_chunk(f, pos: int, limit: int) -> _Chunk:
    if pos + CHUNK_HEAD > limit:
        raise _Framing(f"chunk header at offset {pos} does not fit before offset {limit}")
    f.seek(pos)
    raw = f.read(CHUNK_HEAD)
    if len(raw) < CHUNK_HEAD:
        raise _Framing(f"file ends inside the chunk header at offset {pos}")
    tc, value = struct.unpack("<Iq", raw)
    body = pos + CHUNK_HEAD
    if tc & _SHORT:
        return _Chunk(tc, value, pos, body, body)
    if value < 0:
        raise _Framing(f"chunk 0x{tc:08x} at offset {pos} has a negative length ({value})")
    end = body + value
    if end > limit:
        raise _Framing(
            f"chunk 0x{tc:08x} at offset {pos} declares {value} bytes, "
            f"but only {max(limit - body, 0)} remain before offset {limit}"
        )
    return _Chunk(tc, value, pos, body, end)


def _children(f, parent: _Chunk):
    pos = parent.body
    end = parent.payload_end
    while pos < end:
        c = _read_chunk(f, pos, end)
        yield c
        pos = c.end


def _uuid_at(f, pos: int, limit: int):
    if pos + 16 > limit:
        return None
    f.seek(pos)
    raw = f.read(16)
    return str(uuid.UUID(bytes_le=raw)) if len(raw) == 16 else None


@dataclass
class _Group:
    records: int = 0
    bytes: int = 0


class _Groups:
    """Counts per id with a cap on distinct ids, so hostile files cannot grow memory."""

    def __init__(self):
        self.items: dict = {}
        self.other = _Group()
        self.other_ids = 0

    def add(self, key, nbytes: int, records: int = 1):
        g = self.items.get(key)
        if g is None:
            if len(self.items) >= MAX_GROUPS:
                self.other_ids += 1
                g = self.other
            else:
                g = self.items[key] = _Group()
        g.records += records
        g.bytes += nbytes

    def to_list(self, id_key: str, count_key: str) -> list[dict]:
        rows = [
            {id_key: k, "name": names.KNOWN_IDS.get(k) if k else None, count_key: g.records, "bytes": g.bytes}
            for k, g in self.items.items()
        ]
        rows.sort(key=lambda r: (-r["bytes"], r[id_key] or ""))
        if self.other.records:
            rows.append({
                id_key: None,
                "name": f"other (more than {MAX_GROUPS} distinct ids, not listed)",
                count_key: self.other.records,
                "bytes": self.other.bytes,
            })
        return rows


@dataclass
class Section:
    name: str
    offset: int
    bytes: int
    typecode: int | None = None
    records: int | None = None
    complete: bool | None = None
    children: list = field(default_factory=list)


@dataclass
class ScanResult:
    path: str
    file_bytes: int
    archive_version: int
    sections: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    object_count: int = 0
    object_record_bytes: int = 0
    parts: dict = field(default_factory=lambda: {k: 0 for k in PART_KEYS})
    by_type: dict = field(default_factory=dict)
    top: list = field(default_factory=list)
    plugin_records: _Groups = field(default_factory=_Groups)
    object_user_data: _Groups = field(default_factory=_Groups)

    def error(self, message: str):
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(message)
        elif len(self.errors) == MAX_ERRORS:
            self.errors.append("further problems not listed")

    @property
    def accounted_bytes(self) -> int:
        return sum(s.bytes for s in self.sections)

    def to_dict(self) -> dict:
        total = self.file_bytes or 1

        def pct(n):
            return round(100.0 * n / total, 2)

        sections = []
        for s in self.sections:
            row = {"name": s.name, "offset": s.offset, "bytes": s.bytes, "percent": pct(s.bytes)}
            if s.typecode is not None:
                row["typecode"] = f"0x{s.typecode:08x}"
            if s.records is not None:
                row["records"] = s.records
                row["complete"] = bool(s.complete)
                row["children"] = s.children
            sections.append(row)
        by_type = [
            {"type": t, "count": v["count"], "bytes": v["bytes"], "largest": v["largest"]}
            for t, v in self.by_type.items()
        ]
        by_type.sort(key=lambda r: (-r["bytes"], r["type"]))
        return {
            "schema": "3dm-size/1",
            "file": self.path,
            "file_bytes": self.file_bytes,
            "accounted_bytes": self.accounted_bytes,
            "archive_version": self.archive_version,
            "rhino_format": names.RHINO_FORMATS.get(self.archive_version),
            "sections": sections,
            "objects": {
                "count": self.object_count,
                "record_bytes": self.object_record_bytes,
                "by_type": by_type,
                "parts": dict(self.parts),
                "top": self.top,
            },
            "user_data": {
                "plugin_records": self.plugin_records.to_list("id", "records"),
                "object_user_data": self.object_user_data.to_list("application_id", "chunks"),
            },
            "errors": list(self.errors),
            "notes": list(self.notes),
        }


def _check_header(f, size: int) -> int:
    f.seek(0)
    head = f.read(HEADER_LEN)
    if len(head) < HEADER_LEN or not head.startswith(MAGIC):
        raise SizeError("not a Rhino .3dm file: the 32-byte header text is missing")
    field_ = head[len(MAGIC):].strip()
    if not field_.isdigit():
        raise SizeError("not a Rhino .3dm file: the archive version in the header is not a number")
    version = int(field_)
    if version < MIN_VERSION:
        raise SizeError(
            f"archive version {version} is not supported (this tool reads archive versions "
            f"{MIN_VERSION} and later, written by Rhino 5 and newer)"
        )
    return version


def _app_id(f, ud: _Chunk):
    """Application id of one user-data chunk, or None when the header is not as expected."""
    try:
        if ud.payload_end - ud.body < 1 + CHUNK_HEAD:
            return None
        hdr = _read_chunk(f, ud.body + 1, ud.payload_end)
        if hdr.tc != TC_CLASS_UD_HEADER or hdr.payload_end - hdr.body < _USERDATA_HEADER_MIN:
            return None
        return _uuid_at(f, hdr.body + _APP_ID_OFFSET, hdr.payload_end)
    except _Framing:
        return None


def _scan_object_record(f, rec: _Chunk, res: ScanResult, top: int, seq: int):
    parts = {k: 0 for k in PART_KEYS}
    otype = None
    oid = None
    layer = None
    try:
        for c in _children(f, rec):
            if c.tc == TC_OBJECT_TYPE:
                otype = c.value & 0xFFFFFFFF
            elif c.tc == TC_CLASS:
                for g in _children(f, c):
                    if g.tc == TC_CLASS_DATA:
                        parts["geometry"] += g.size
                    elif g.tc == TC_CLASS_UD:
                        parts["geometry_user_data"] += g.size
                        res.object_user_data.add(_app_id(f, g), g.size)
            elif c.tc == TC_OBJECT_ATTRS:
                parts["attributes"] += c.size
                if c.payload_end - c.body >= 21:
                    f.seek(c.body)
                    raw = f.read(21)
                    if len(raw) == 21 and raw[0] >> 4 == 2:
                        oid = str(uuid.UUID(bytes_le=raw[1:17]))
                        layer = struct.unpack("<i", raw[17:21])[0]
            elif c.tc == TC_OBJECT_ATTRS_UD:
                parts["attributes_user_data"] += c.size
                for g in _children(f, c):
                    if g.tc == TC_CLASS_UD:
                        res.object_user_data.add(_app_id(f, g), g.size)
            elif c.tc == TC_OBJECT_HISTORY:
                parts["history"] += c.size
    except _Framing as e:
        res.error(f"object record at offset {rec.pos}: {e}")
    parts["other"] = rec.size - sum(v for k, v in parts.items() if k != "other")
    if parts["other"] < 0:  # overlapping counts cannot happen with valid framing; stay safe
        parts["other"] = 0
    for k, v in parts.items():
        res.parts[k] += v
    tname = "unknown" if otype is None else names.OBJECT_TYPES.get(otype, f"type 0x{otype:08x}")
    agg = res.by_type.setdefault(tname, {"count": 0, "bytes": 0, "largest": 0})
    agg["count"] += 1
    agg["bytes"] += rec.size
    agg["largest"] = max(agg["largest"], rec.size)
    res.object_count += 1
    res.object_record_bytes += rec.size
    if top > 0:
        entry = {"id": oid, "type": tname, "layer_index": layer, "offset": rec.pos,
                 "bytes": rec.size, "parts": parts}
        item = (rec.size, -seq, entry)
        if len(res.top) < top:
            heapq.heappush(res.top, item)
        elif item > res.top[0]:
            heapq.heapreplace(res.top, item)


def _scan_table(f, chunk: _Chunk, section: Section, res: ScanResult, top: int):
    kids: dict[int, list[int]] = {}
    pending = None  # (plugin id, bytes) from a user-table id chunk waiting for its record
    seq = 0
    section.records = 0
    section.complete = True
    try:
        for c in _children(f, chunk):
            if c.tc == TC_ENDOFTABLE:
                continue
            section.records += 1
            k = kids.setdefault(c.tc, [0, 0])
            k[0] += 1
            k[1] += c.size
            if chunk.tc == TC_OBJECT_TABLE and c.tc == TC_OBJECT_RECORD:
                _scan_object_record(f, c, res, top, seq)
                seq += 1
            elif chunk.tc == TC_USER_TABLE:
                if c.tc == TC_USER_UUID:
                    if pending is not None:
                        res.plugin_records.add(pending[0], pending[1])
                    pending = (_uuid_at(f, c.body, c.payload_end), c.size)
                elif c.tc == TC_USER_RECORD:
                    pid, extra = pending if pending is not None else (None, 0)
                    pending = None
                    res.plugin_records.add(pid, c.size + extra)
                else:
                    res.plugin_records.add(None, c.size)
    except _Framing as e:
        section.complete = False
        res.error(f"{section.name} table: {e}")
    if pending is not None:
        res.plugin_records.add(pending[0], pending[1])
    section.children = sorted(
        (
            {"name": names.RECORDS.get(tc, f"0x{tc:08x}"), "typecode": f"0x{tc:08x}", "records": n, "bytes": b}
            for tc, (n, b) in kids.items()
        ),
        key=lambda r: (-r["bytes"], r["typecode"]),
    )


def scan(path, top: int = 10) -> ScanResult:
    """Scan one .3dm file. Raises SizeError when the file cannot be scanned at all."""
    path = os.fspath(path)
    try:
        f = open(path, "rb")
    except OSError as e:
        raise SizeError(f"cannot read {path}: {e.strerror or e}") from e
    with f:
        try:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            version = _check_header(f, size)
            res = ScanResult(path=path, file_bytes=size, archive_version=version)
            _scan_archive(f, res, size, top)
        except OSError as e:
            raise SizeError(f"cannot read {path}: {e.strerror or e}") from e
    res.top = [e for _, _, e in sorted(res.top, key=lambda t: (-t[0], -t[1]))]
    return res


def _scan_archive(f, res: ScanResult, size: int, top: int):
    res.sections.append(Section("header", 0, HEADER_LEN))
    if res.archive_version > TESTED_MAX_VERSION:
        res.notes.append(
            f"archive version {res.archive_version} is newer than the versions this tool was "
            f"tested with ({MIN_VERSION}-{TESTED_MAX_VERSION}); the numbers have not been checked for it"
        )
    pos = HEADER_LEN
    saw_eof = False
    while pos < size:
        try:
            c = _read_chunk(f, pos, size)
        except _Framing as e:
            res.error(str(e))
            break
        name = names.SECTIONS.get(c.tc, f"unknown chunk 0x{c.tc:08x}")
        sec = Section(name, c.pos, c.size, typecode=c.tc)
        if c.tc & _TABLE_MASK == _TABLE and not c.short:
            _scan_table(f, c, sec, res, top)
        res.sections.append(sec)
        pos = c.end
        if c.tc == TC_EOF:
            saw_eof = True
            if c.end - c.body >= 8:
                f.seek(c.body)
                stored = struct.unpack("<Q", f.read(8))[0]
                if stored != size:
                    res.notes.append(
                        f"the end-of-file chunk records {stored} bytes; the file has {size} bytes"
                    )
            if pos < size:
                res.sections.append(Section("after end of file", pos, size - pos))
                res.notes.append(f"{size - pos} bytes follow the end-of-file chunk")
            break
    if not saw_eof and not res.errors:
        res.error("the file ends without an end-of-file chunk")
    elif not saw_eof:
        res.error("no end-of-file chunk was reached")
