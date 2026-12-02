"""Test-only writer for synthetic Grasshopper 2 ``.ghz`` files (never shipped, never used by ghx-deps).

It emits the ``Requirements.root`` layout ghx-deps reads (README, "Grasshopper 2 .ghz"):

* node: u8 kind (2), name, i32 index, u8 flag, i32 leaf count, i32 node count, leaves, nodes
* leaf: name, i32 marker (-1), i32 type, value
* name/string: 7-bit encoded length + UTF-8

Every byte here is invented for tests; no real Grasshopper 2 file is copied.
"""

from __future__ import annotations

import struct
import zipfile

BOOL, INT32, ID, VERSION, STRING, ID_ARRAY = 1, 4, 0x80, 0x2000, 0x4000, -128


def s7(text) -> bytes:
    raw = text.encode("utf-8") if isinstance(text, str) else bytes(text)
    n, out = len(raw), bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out) + raw


def i32(v: int) -> bytes:
    return struct.pack("<i", v)


def value(t: int, v) -> bytes:
    if t == BOOL:
        return bytes([1 if v else 0])
    if t == INT32:
        return i32(v)
    if t == ID:
        return bytes(v)
    if t == VERSION:
        return b"".join(i32(x) for x in v)
    if t == STRING:
        return s7(v)
    if t == ID_ARRAY:
        return i32(len(v)) + b"".join(bytes(x) for x in v)
    raise ValueError(t)


def leaf(name, t: int, v, *, raw: bytes | None = None, marker: int = -1) -> bytes:
    return s7(name) + i32(marker) + i32(t) + (raw if raw is not None else value(t, v))


def node(name, index: int, leaves=(), children=(), *, kind: int = 2, flag: int = 0,
         leaf_count: int | None = None, node_count: int | None = None) -> bytes:
    leaves, children = list(leaves), list(children)
    return (bytes([kind]) + s7(name) + i32(index) + bytes([flag])
            + i32(len(leaves) if leaf_count is None else leaf_count)
            + i32(len(children) if node_count is None else node_count)
            + b"".join(leaves) + b"".join(children))


def gid(n: int) -> bytes:
    """A made-up 16-byte id (4 zero bytes like every id seen so far, then n)."""
    return b"\x00\x00\x00\x00" + n.to_bytes(12, "little")


def plugin(index: int, name: str, version=(9, 1, 26314, 9001), core: bool = True, ident: int | None = None,
           objects: int | None = 2, extra=()) -> bytes:
    leaves = [leaf("core", BOOL, core), leaf("id", ID, gid(100 + index if ident is None else ident)),
              leaf("name", STRING, name)]
    if objects is not None:
        leaves.append(leaf("objects", ID_ARRAY, [gid(1000 + index * 50 + k) for k in range(objects)]))
    leaves.append(leaf("version", VERSION, version))
    leaves += list(extra)
    return node("plugin", index, leaves)


def requirements(plugins, count: int | None = None) -> bytes:
    plugins = list(plugins)
    return node("Requirements", -1, [leaf("count", INT32, len(plugins) if count is None else count)], plugins)


CORE = [("Grasshopper", 7), ("Curve Geometry", 1), ("Display", 1)]


def core_rows(start: int = 0):
    return [plugin(start + i, n, objects=o) for i, (n, o) in enumerate(CORE)]


def version_entry() -> bytes:
    return b"\x02" + bytes(range(1, 25))


def make_ghz(path, req: bytes | None, *, version: bytes | None = None, extra: dict | None = None,
             compression=zipfile.ZIP_DEFLATED, req_name: str = "Requirements.root"):
    with zipfile.ZipFile(path, "w", compression=compression) as zf:
        zf.writestr("version", version_entry() if version is None else version, compress_type=zipfile.ZIP_STORED)
        zf.writestr("Document.root", b"\x02synthetic document, never read")
        if req is not None:
            zf.writestr(req_name, req)
        zf.writestr("canvas.png", b"not a png")
        for k, v in (extra or {}).items():
            zf.writestr(k, v)
    return path


def sample(path, third_party=(("Example Plugin", (1, 2, 3, 4)),), **kw):
    """Core rows plus the given third-party rows (core = false)."""
    rows = core_rows()
    for j, (name, ver) in enumerate(third_party):
        rows.append(plugin(len(rows), name, version=ver, core=False, ident=500 + j, objects=3))
    return make_ghz(path, requirements(rows), **kw)
