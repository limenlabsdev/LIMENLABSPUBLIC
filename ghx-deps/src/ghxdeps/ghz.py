"""Read the plug-in requirements of a Grasshopper 2 ``.ghz`` (its ``Requirements.root`` entry).

A ``.ghz`` is a zip archive. Grasshopper 2 stores the plug-ins a document relied on when it
was saved in an entry named ``Requirements.root`` (SDK: ``PluginRequirements``). That entry is
one tree of nodes in Grasshopper 2's binary IO format; the layout below was worked out from
public sample files and the public SDK documentation (no Grasshopper or Rhino code used):

* node: ``u8`` kind (2) | name | ``i32`` index | ``u8`` (always 0 so far) | ``i32`` leaf count |
  ``i32`` node count | leaves | child nodes
* leaf: name | ``i32`` (always -1 so far) | ``i32`` type | value
* names and strings: 7-bit encoded length, then UTF-8
* types: 1 bool, 4 int32, 0x80 16-byte id, 0x2000 version (4 x int32), 0x4000 string,
  0xFFFFFF80 array of ids (``i32`` count, then ids)

The root node ``Requirements`` has a ``count`` leaf and ``count`` child nodes named ``plugin``,
each with ``core``, ``id``, ``name``, ``version`` and usually ``objects`` (ids of the object
types the plug-in contributed). Only this entry is read; ``Document.root`` is not.

Input is untrusted. Anything unexpected (unknown node kind or value type, a limit exceeded,
a truncated value, trailing bytes, a count that does not match) raises :class:`GhzError`
naming the byte offset; a partial list is never returned. Unknown leaf names with a known
type are kept (``unknown_fields``). Only the standard library is used.
"""

from __future__ import annotations

import re
import struct
import uuid
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path

ENTRY = "Requirements.root"
MAX_REQUIREMENTS_BYTES = 1024 * 1024      # 1 MiB uncompressed (largest seen: 1,941 bytes)
MAX_VERSION_BYTES = 4096
MAX_PLUGINS_TXT_BYTES = 1024 * 1024
MAX_RATIO = 1000                          # uncompressed : compressed
MAX_LEAVES = 64                           # per node
MAX_NODES = 64                            # child nodes per node (the root may have MAX_PLUGINS)
MAX_PLUGINS = 10_000
MAX_ARRAY = 100_000
MAX_STRING = 4096                         # bytes
MAX_DEPTH = 8
PLUGINS_TXT_LINES = 50
PLUGINS_TXT_ENTRIES = MAX_PLUGINS

NODE_KIND = 2
T_BOOL, T_INT32, T_ID, T_VERSION, T_STRING, T_ID_ARRAY = 1, 4, 0x80, 0x2000, 0x4000, -128
TYPE_NAMES = {T_BOOL: "bool", T_INT32: "int32", T_ID: "id", T_VERSION: "version", T_STRING: "string",
              T_ID_ARRAY: "id array"}
_I32 = struct.Struct("<i")
_CONTROL = re.compile(r"\x1b|[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")


class GhzError(Exception):
    """Requirements.root (or the archive around it) could not be read. Message is user-facing."""


def guid_text(hex_id: str) -> str:
    """The 16 id bytes (32 hex digits) as a GUID string, read in .NET byte order.

    Grasshopper 2 writes plug-in ids the way .NET's ``Guid.ToByteArray`` does: the first three
    groups little-endian. Read that way, the ids of public sample files match the ids the same
    files list in ``Plugins.txt``. Returns "" when the text is not 32 hex digits.
    """
    if not re.fullmatch(r"[0-9a-fA-F]{32}", hex_id or ""):
        return ""
    return str(uuid.UUID(bytes_le=bytes.fromhex(hex_id)))


_PLUGINS_TXT_ROW = re.compile(
    r'\s*(STANDARD|[0-9A-Fa-f]{8})-([0-9A-Fa-f]{4})-([0-9A-Fa-f]{4})-([0-9A-Fa-f]{4})-([0-9A-Fa-f]{12})'
    r'\s+\(([^()]{0,64})\)\s+"(.*)"\s*')


def parse_plugins_txt(lines) -> list[dict]:
    """Best-effort rows from Plugins.txt lines of the form <id> (<version>) "<name>".

    The format is not documented; it was seen in public files saved before Grasshopper 2 wrote
    Requirements.root. A first group written as the word STANDARD (seen for every plug-in shipped
    with Grasshopper) is read as 00000000 and the row gets ``standard: true``. Lines that do not
    match are skipped. Text is cleaned; at most PLUGINS_TXT_ENTRIES rows are returned (see
    :func:`scan_plugins_txt` for the total count).
    """
    return scan_plugins_txt(lines)[0]


def scan_plugins_txt(lines) -> tuple[list[dict], int]:
    """``(rows, total)``: the first PLUGINS_TXT_ENTRIES matching rows, in file order, and the number
    of lines that match in the whole input (so a caller can say when the list was cut).
    Duplicate rows are kept as they are in the file; see :func:`distinct_plugins_txt_rows`.
    """
    rows, total = [], 0
    for line in lines:
        m = _PLUGINS_TXT_ROW.fullmatch(line)
        if m is None:
            continue
        total += 1
        if len(rows) >= PLUGINS_TXT_ENTRIES:
            continue
        first = m.group(1)
        std = first == "STANDARD"
        guid = "-".join(["00000000" if std else first, *m.group(2, 3, 4, 5)]).lower()
        rows.append({"id": "-".join(m.group(1, 2, 3, 4, 5)), "guid": guid, "standard": std,
                     "version": clean(m.group(6).strip())[:MAX_STRING], "name": clean(m.group(7))[:MAX_STRING]})
    return rows, total


def distinct_plugins_txt_rows(rows: list[dict]) -> list[dict]:
    """Rows with repeats removed, first occurrence kept, file order kept. Two rows are the same when
    their GUID (lower case; STANDARD read as 00000000), version and name are equal."""
    seen, out = set(), []
    for r in rows:
        key = (r["guid"], r["version"], r["name"])
        if key not in seen:
            seen.add(key)
            out.append(r)
    return out


def clean(text: str) -> str:
    """Untrusted text for reports: control characters, ESC and bidi overrides become '?'."""
    return _CONTROL.sub("?", text)


@dataclass
class Leaf:
    name: str
    marker: int
    type: int
    value: object
    offset: int


@dataclass
class Node:
    name: str
    index: int
    flag: int
    offset: int
    leaves: list = field(default_factory=list)
    children: list = field(default_factory=list)


@dataclass(frozen=True)
class Plugin:
    name: str
    version: str
    core: bool
    gh2_id: str
    object_types: int | None
    unknown_fields: tuple = ()

    @property
    def gh2_guid(self) -> str:
        return guid_text(self.gh2_id)


@dataclass
class GhzRequirements:
    entry: str
    archive_version: int | None
    plugins: list


class _Reader:
    def __init__(self, data: bytes):
        self.b, self.p = data, 0

    def fail(self, what: str, at: int | None = None):
        raise GhzError(f"{what} at byte {self.p if at is None else at}")

    def take(self, n: int, what: str) -> bytes:
        if n < 0 or self.p + n > len(self.b):
            self.fail(f"truncated {what} (needs {n} byte(s), {len(self.b) - self.p} left)")
        v = self.b[self.p:self.p + n]
        self.p += n
        return v

    def u8(self, what: str) -> int:
        return self.take(1, what)[0]

    def i32(self, what: str) -> int:
        return _I32.unpack(self.take(4, what))[0]

    def s7(self, what: str) -> str:
        start, n, shift = self.p, 0, 0
        for _ in range(5):
            c = self.u8(f"{what} length")
            n |= (c & 0x7F) << shift
            shift += 7
            if c < 0x80:
                break
        else:
            self.fail(f"{what} length is not a valid 7-bit encoded number", start)
        if n > MAX_STRING:
            self.fail(f"{what} string of {n} bytes is longer than {MAX_STRING}", start)
        raw = self.take(n, what)
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            self.fail(f"{what} is not valid UTF-8", start)


def _value(r: _Reader, t: int, at: int):
    if t == T_BOOL:
        v = r.u8("bool value")
        if v > 1:
            r.fail(f"bool value {v} is not 0 or 1", r.p - 1)
        return bool(v)
    if t == T_INT32:
        return r.i32("int32 value")
    if t == T_ID:
        return r.take(16, "id value").hex()
    if t == T_VERSION:
        return ".".join(str(r.i32("version value")) for _ in range(4))
    if t == T_STRING:
        return r.s7("string value")
    if t == T_ID_ARRAY:
        start = r.p
        n = r.i32("array count")
        if not 0 <= n <= MAX_ARRAY:
            r.fail(f"array count {n} is outside 0..{MAX_ARRAY}", start)
        return tuple(r.take(16, "array id").hex() for _ in range(n))
    r.fail(f"unknown value type {t & 0xFFFFFFFF:#x} (this file may come from a newer Grasshopper 2 "
           "than ghx-deps understands)", at)


def _node(r: _Reader, depth: int) -> Node:
    if depth > MAX_DEPTH:
        r.fail(f"node nesting depth over {MAX_DEPTH}")
    start = r.p
    kind = r.u8("node kind")
    if kind != NODE_KIND:
        r.fail(f"unknown node kind {kind}", start)
    name = r.s7("node name")
    node = Node(name=name, index=r.i32("node index"), flag=r.u8("node flag"), offset=start)
    at = r.p
    n_leaves = r.i32("leaf count")
    if not 0 <= n_leaves <= MAX_LEAVES:
        r.fail(f"leaf count {n_leaves} is outside 0..{MAX_LEAVES}", at)
    at = r.p
    n_nodes = r.i32("node count")
    cap = MAX_PLUGINS if depth == 0 else MAX_NODES
    if not 0 <= n_nodes <= cap:
        r.fail(f"node count {n_nodes} is outside 0..{cap}", at)
    for _ in range(n_leaves):
        at = r.p
        lname = r.s7("leaf name")
        marker = r.i32("leaf marker")
        tat = r.p
        t = r.i32("leaf type")
        node.leaves.append(Leaf(lname, marker, t, _value(r, t, tat), at))
    for _ in range(n_nodes):
        node.children.append(_node(r, depth + 1))
    return node


def decode_tree(data: bytes) -> Node:
    """The node tree of a Requirements.root entry. Raises GhzError (with byte offset)."""
    r = _Reader(data)
    root = _node(r, 0)
    if r.p != len(data):
        r.fail(f"{len(data) - r.p} trailing byte(s) after the requirements tree")
    return root


_REQUIRED = {"core": T_BOOL, "id": T_ID, "name": T_STRING, "version": T_VERSION}
_OPTIONAL = {"objects": T_ID_ARRAY}


def _fields(node: Node) -> dict:
    out = {}
    for leaf in node.leaves:
        if leaf.name in out:
            raise GhzError(f"leaf '{clean(leaf.name)}' appears twice in node '{clean(node.name)}' "
                           f"at byte {leaf.offset}")
        out[leaf.name] = leaf
    return out


def to_plugins(root: Node) -> list[Plugin]:
    """Plug-in rows from a decoded Requirements tree. Raises GhzError."""
    if root.name != "Requirements":
        raise GhzError(f"root node is named '{clean(root.name)}', not 'Requirements', at byte {root.offset}")
    rf = _fields(root)
    count = rf.get("count")
    if count is None or count.type != T_INT32:
        raise GhzError(f"the Requirements node has no int32 'count' leaf at byte {root.offset}")
    if count.value != len(root.children):
        raise GhzError(f"Requirements count {count.value} does not match its {len(root.children)} plugin "
                       f"node(s) at byte {count.offset}")
    plugins = []
    for child in root.children:
        if child.name != "plugin":
            raise GhzError(f"unexpected node '{clean(child.name)}' (expected 'plugin') at byte {child.offset}")
        if child.children:
            raise GhzError(f"plugin node has {len(child.children)} unexpected child node(s) at byte {child.offset}")
        f = _fields(child)
        for key, t in {**_REQUIRED, **_OPTIONAL}.items():
            leaf = f.get(key)
            if leaf is None:
                if key in _REQUIRED:
                    raise GhzError(f"plugin node has no '{key}' leaf at byte {child.offset}")
            elif leaf.type != t:
                raise GhzError(f"plugin leaf '{key}' has type {leaf.type & 0xFFFFFFFF:#x}, expected "
                               f"{TYPE_NAMES[t]}, at byte {leaf.offset}")
        unknown = tuple(sorted((clean(k), tuple(clean(x) if isinstance(x, str) else x for x in v.value)
                                if isinstance(v.value, tuple) else (clean(v.value) if isinstance(v.value, str)
                                                                    else v.value))
                               for k, v in f.items() if k not in _REQUIRED and k not in _OPTIONAL))
        objects = f.get("objects")
        plugins.append(Plugin(name=clean(f["name"].value), version=f["version"].value, core=f["core"].value,
                              gh2_id=f["id"].value, object_types=None if objects is None else len(objects.value),
                              unknown_fields=unknown))
    return plugins


# ---- zip access --------------------------------------------------------------------------------

def _read_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int, what: str) -> bytes:
    if info.flag_bits & 0x1:
        raise GhzError(f"the {what} entry is encrypted")
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        raise GhzError(f"the {what} entry uses compression method {info.compress_type} (only stored and "
                       "deflate are read)")
    if info.file_size > cap:
        raise GhzError(f"the {what} entry is larger than {cap // 1024 // 1024 or 1} MiB "
                       f"({info.file_size} bytes declared)" if cap >= 1024 * 1024 else
                       f"the {what} entry is larger than {cap} bytes ({info.file_size} bytes declared)")
    if info.file_size > MAX_RATIO * max(info.compress_size, 1):
        raise GhzError(f"the {what} entry's compression ratio is over {MAX_RATIO}:1")
    try:
        with zf.open(info) as fh:
            data = fh.read(cap + 1)
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError, NotImplementedError,
            ValueError) as exc:
        raise GhzError(f"the {what} entry could not be extracted ({exc})") from None
    if len(data) > cap:
        raise GhzError(f"the {what} entry is larger than its declared size and the {cap}-byte limit")
    return data


def _find(zf: zipfile.ZipFile, name: str) -> zipfile.ZipInfo | None:
    """An entry at the archive root: exact name first, then a single case-insensitive match."""
    infos = zf.infolist()
    exact = [i for i in infos if i.filename == name]
    if len(exact) > 1:
        raise GhzError(f"the archive has {len(exact)} entries named {name}")
    if exact:
        return exact[0]
    loose = [i for i in infos if i.filename.lower() == name.lower()]
    if len(loose) > 1:
        raise GhzError(f"the archive has {len(loose)} entries named {name} in different letter case")
    return loose[0] if loose else None


class NoRequirements(Exception):
    """No Requirements.root at the archive root.

    ``plugins_txt``: first lines of Plugins.txt, if any. ``plugins_txt_entries``: the rows of
    Plugins.txt that match its observed format (see :func:`parse_plugins_txt`), or None.
    ``plugins_txt_rows``: how many lines matched in the whole entry (may exceed the rows kept).
    ``plugins_txt_error``: why a Plugins.txt that is present was not read (over its size limit,
    encrypted, over the compression ratio, ...), else None.
    """

    def __init__(self, plugins_txt: list[str] | None, plugins_txt_entries: list[dict] | None = None,
                 plugins_txt_rows: int | None = None, plugins_txt_error: str | None = None):
        super().__init__("no Requirements.root")
        self.plugins_txt = plugins_txt
        self.plugins_txt_entries = plugins_txt_entries
        self.plugins_txt_rows = (len(plugins_txt_entries) if plugins_txt_rows is None and plugins_txt_entries
                                 is not None else plugins_txt_rows)
        self.plugins_txt_error = plugins_txt_error


def read_requirements(path: str | Path) -> GhzRequirements:
    """Requirements of a .ghz. Raises NoRequirements, GhzError, or zipfile.BadZipFile/OSError.

    The caller has already walked the central directory with ``container.describe_zip`` (which
    caps the entry count), so ``zipfile`` here never sees more than that many entries.
    """
    with zipfile.ZipFile(path) as zf:
        info = _find(zf, ENTRY)
        if info is None:
            txt = _find(zf, "Plugins.txt")
            lines = entries = total = None
            if txt is not None:
                try:
                    raw = _read_entry(zf, txt, MAX_PLUGINS_TXT_BYTES, "Plugins.txt")
                except GhzError as exc:   # the Plugins.txt is the problem, not Requirements.root
                    raise NoRequirements(None, None, None, str(exc)) from None
                decoded = raw.decode("utf-8", errors="replace")
                lines = [clean(x)[:MAX_STRING] for x in decoded.splitlines()[:PLUGINS_TXT_LINES]]
                rows = re.split(r"\r\n|\r|\n", decoded.removeprefix("\ufeff"))
                entries, total = scan_plugins_txt(rows)   # line breaks only: U+2028 inside a name stays in it
            raise NoRequirements(lines, entries, total)
        data = _read_entry(zf, info, MAX_REQUIREMENTS_BYTES, ENTRY)
        ver = _find(zf, "version")
        archive_version = None
        if ver is not None:
            vb = _read_entry(zf, ver, MAX_VERSION_BYTES, "version")
            archive_version = vb[0] if vb else None
    return GhzRequirements(entry=clean(info.filename), archive_version=archive_version,
                           plugins=to_plugins(decode_tree(data)))
