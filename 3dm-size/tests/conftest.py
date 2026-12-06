"""Shared helpers: fixture paths and a tiny pure-Python .3dm chunk builder.

The builder writes the chunk framing documented in the openNURBS headers
(typecode, 8-byte length for archive versions >= 50, CRC bytes inside the
length for CRC-flagged typecodes). It does not compute CRCs: 3dm-size does
not check them.
"""
from __future__ import annotations

import json
import struct
import uuid
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"
VERSIONS = (50, 60, 70, 80, 90)

TC_COMMENT = 0x00000001
TC_EOF = 0x00007FFF
TC_ENDOFTABLE = 0xFFFFFFFF
TC_PROPERTIES = 0x10000014
TC_SETTINGS = 0x10000015
TC_BITMAP = 0x10000016
TC_MATERIAL = 0x10000010
TC_LAYER = 0x10000011
TC_OBJECT = 0x10000013
TC_USER = 0x10000017
TC_OBJECT_RECORD = 0x20008070
TC_OBJECT_TYPE = 0x82000071
TC_OBJECT_ATTRS = 0x02008072
TC_OBJECT_ATTRS_UD = 0x02000073
TC_OBJECT_HISTORY = 0x02008074
TC_OBJECT_END = 0x8200007F
TC_CLASS = 0x00027FFA
TC_CLASS_UUID = 0x0002FFFB
TC_CLASS_DATA = 0x0002FFFC
TC_CLASS_UD = 0x00027FFD
TC_CLASS_UD_HEADER = 0x0002FFF9
TC_CLASS_END = 0x80027FFF
TC_USER_UUID = 0x20008080
TC_USER_RECORD = 0x20000081

OPENNURBS4_ID = "17b3ecda-17ba-4e45-9e67-a2b8d9be520d"
RDK_ID = "16592d58-4a2f-401d-bf5e-3b87741c1b1b"


def lchunk(tc: int, body: bytes = b"") -> bytes:
    crc = b"\0\0\0\0" if tc & 0x8000 else b""
    return struct.pack("<Iq", tc, len(body) + len(crc)) + body + crc


def schunk(tc: int, value: int) -> bytes:
    return struct.pack("<Iq", tc, value)


def header(version: int = 80) -> bytes:
    return b"3D Geometry File Format " + f"{version:>8}".encode()


def table(tc: int, records: list[bytes] = ()) -> bytes:
    return lchunk(tc, b"".join(records) + schunk(TC_ENDOFTABLE, 0))


def userdata_chunk(app: str, payload: bytes = b"x" * 20) -> bytes:
    hdr = (
        uuid.UUID(OPENNURBS4_ID).bytes_le
        + uuid.UUID(OPENNURBS4_ID).bytes_le
        + struct.pack("<i", 1)
        + b"\0" * 128
        + uuid.UUID(app).bytes_le
    )
    body = b"\x22" + lchunk(TC_CLASS_UD_HEADER, hdr) + lchunk(0x40008000, payload)
    return lchunk(TC_CLASS_UD, body)


def object_record(otype: int = 4, oid: str | None = None, layer: int = 0,
                  geom: bytes = b"g" * 40, geom_ud: list[bytes] = (),
                  attrs_ud: list[bytes] = (), history: bytes | None = None) -> bytes:
    oid = oid or str(uuid.uuid4())
    cls = (
        lchunk(TC_CLASS_UUID, uuid.UUID(OPENNURBS4_ID).bytes_le)
        + lchunk(TC_CLASS_DATA, geom)
        + b"".join(geom_ud)
        + schunk(TC_CLASS_END, 0)
    )
    attrs = b"\x2d" + uuid.UUID(oid).bytes_le + struct.pack("<i", layer) + b"\0" * 8
    body = schunk(TC_OBJECT_TYPE, otype) + lchunk(TC_CLASS, cls) + lchunk(TC_OBJECT_ATTRS, attrs)
    if attrs_ud:
        body += lchunk(TC_OBJECT_ATTRS_UD, b"".join(attrs_ud) + schunk(TC_CLASS_END, 0))
    if history is not None:
        body += lchunk(TC_OBJECT_HISTORY, history)
    body += schunk(TC_OBJECT_END, 0)
    return lchunk(TC_OBJECT_RECORD, body)


def user_entry(plugin: str, payload: bytes) -> bytes:
    return lchunk(TC_USER_UUID, uuid.UUID(plugin).bytes_le + b"\0" * 37) + lchunk(TC_USER_RECORD, payload)


def archive(tables: list[bytes], version: int = 80, eof: bool = True) -> bytes:
    body = header(version) + b"".join(tables)
    if eof:
        total = len(body) + 12 + 8
        body += struct.pack("<Iq", TC_EOF, 8) + struct.pack("<Q", total)
    return body


def minimal(objects: list[bytes] = (), user: list[bytes] = (), version: int = 80) -> bytes:
    return archive(
        [
            lchunk(TC_COMMENT, b"synthetic"),
            table(TC_PROPERTIES),
            table(TC_OBJECT, list(objects)),
            table(TC_USER, list(user)),
        ],
        version,
    )


@pytest.fixture(params=VERSIONS, ids=[f"v{v}" for v in VERSIONS])
def mixed(request) -> Path:
    return DATA / f"mixed_v{request.param}.3dm"


@pytest.fixture(scope="session")
def expected() -> dict:
    return json.loads((DATA / "mixed_expected.json").read_text())


@pytest.fixture
def write(tmp_path):
    def _write(data: bytes, name: str = "t.3dm") -> Path:
        p = tmp_path / name
        p.write_bytes(data)
        return p
    return _write
