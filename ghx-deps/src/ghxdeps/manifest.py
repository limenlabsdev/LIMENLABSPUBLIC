"""Read the plug-in libraries, components and file references stored in a .ghx or .gh file.

A .ghx is the XML form of a Grasshopper archive: nested ``<chunk>`` elements
holding typed ``<item>`` values. This module reads it with the standard-library
XML parser. A binary .gh holds the same tree; ``ghio_binary`` (best-effort,
standard library only) turns it into the same elements, so the dependency
logic below is shared by both formats. GH_IO is never used.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
import zipfile
from pathlib import Path

from .container import describe_zip, ghz_message, is_zip
from .ghio_binary import GhBinaryError, detect_format, read_gh_tree

SCRIPT_COMPONENT_NAMES = frozenset({
    "C# Script", "VB Script", "Python 3 Script", "IronPython 2 Script",
    "GhPython Script", "Python Script",
})
FILE_EXTENSIONS = (
    ".3dm", ".gh", ".ghx", ".csv", ".txt", ".json", ".xml", ".xlsx", ".xls", ".dwg", ".dxf",
    ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".shp", ".geojson", ".obj", ".stl",
    ".ifc", ".epw", ".gha", ".dll",
)
_ABS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\|/)")
NULL_ID = "00000000-0000-0000-0000-000000000000"
_GUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class GhxError(Exception):
    """The file could not be read as a .ghx definition. Message is user-facing.

    ``detail`` optionally carries machine-readable facts (e.g. the zip entries of a
    ``.ghz``) for the JSON report.
    """

    def __init__(self, message: str, detail: dict | None = None):
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True)
class Library:
    name: str
    version: str
    assembly_version: str
    assembly_full_name: str
    author: str
    id: str

    def to_dict(self) -> dict[str, str]:
        return {"name": self.name, "version": self.version, "assembly_version": self.assembly_version,
                "assembly_full_name": self.assembly_full_name, "author": self.author, "id": self.id}

    @property
    def display_version(self) -> str:
        return self.version or self.assembly_version or ""


def assembly_name(lib: Library) -> str:
    """Simple name of the library's assembly ('GhPython' from 'GhPython, Version=...'), or ''."""
    return lib.assembly_full_name.split(",", 1)[0].strip()


# One library identity, used by the allowlist, --installed, readiness de-duplication and
# the reports, so they can never disagree. Some .ghx files record a library with the null
# Id and an empty Name; only the assembly name tells those apart, so the null Id is
# treated as "no Id" and never matches anything.

def has_id(lib: Library) -> bool:
    """True if the library's Id is a GUID other than the null GUID."""
    return bool(_GUID.match(lib.id or "")) and lib.id.lower() != NULL_ID


def identity(lib: Library) -> tuple[str, str, str]:
    """De-duplication key: ('id', id, Name) when the library has an Id, else ('asm', Name, assembly)."""
    if has_id(lib):
        return ("id", lib.id.lower(), lib.name)
    return ("asm", lib.name, assembly_name(lib).lower())


def match_keys(lib: Library, assemblies=()) -> set[str]:
    """Lower-case strings a list entry may use for this library (never '' and never the null Id)."""
    keys = {lib.name.lower(), assembly_name(lib).lower()} | {a.lower() for a in assemblies}
    if has_id(lib):
        keys.add(lib.id.lower())
    return keys - {""}


def display_name(lib: Library) -> str:
    """Name, else assembly simple name, else Id (never empty unless all three are)."""
    return lib.name or assembly_name(lib) or lib.id


@dataclass
class Manifest:
    path: str
    grasshopper_version: str | None = None
    archive_version: str | None = None
    libraries: list[Library] = field(default_factory=list)
    components: Counter = field(default_factory=Counter)   # (name, type guid) -> count
    script_components: Counter = field(default_factory=Counter)
    clusters: int = 0
    file_references: list[str] = field(default_factory=list)
    source_format: str = "ghx"   # "ghx" (XML) or "gh" (binary, best-effort reader)
    warnings: list[str] = field(default_factory=list)

    @property
    def object_count(self) -> int:
        return sum(self.components.values())


def _items(chunk) -> dict[str, ET.Element]:
    items = chunk.find("items") if chunk is not None else None
    if items is None:
        return {}
    return {i.get("name"): i for i in items.findall("item")}


def _text(chunk, name: str) -> str:
    el = _items(chunk).get(name)
    return (el.text or "").strip() if el is not None else ""


def _version(el) -> str | None:
    if el is None:
        return None
    parts = [(el.findtext(k) or "").strip() for k in ("Major", "Minor", "Revision")]
    return ".".join(parts) if any(parts) else (el.text or "").strip() or None


def _subchunks(chunk, name: str):
    chunks = chunk.find("chunks") if chunk is not None else None
    return [] if chunks is None else chunks.findall(f"chunk[@name='{name}']")


def _child(chunk, name: str):
    found = _subchunks(chunk, name)
    return found[0] if found else None


GH_HINT = "in Grasshopper use File > Save As and choose .ghx, then run again."
HEAD_BYTES = 4096


def read_definition(path: str | Path, *, allow_gh: bool = False) -> tuple[ET.Element, ET.Element]:
    """(root, Definition chunk) of a .ghx; of a binary .gh too when ``allow_gh`` is true.

    Tools that have not been checked against binary input keep the default and
    reject .gh files with the long-standing message.
    """
    root, definition, _fmt, _warnings = load_definition(path, allow_gh=allow_gh)
    return root, definition


def load_definition(path: str | Path, *, allow_gh: bool = True):
    """(root, Definition chunk, source format "ghx" | "gh", warnings). Raises GhxError.

    The format is detected from the file's first bytes; the suffix is only used in
    messages. A .ghz or zip is recognised and rejected as before.
    """
    p = Path(path)
    if not allow_gh and p.suffix.lower() == ".gh":
        raise GhxError(
            f"'{p}' is a binary .gh file. This command reads .ghx (XML) only: {GH_HINT}")
    if p.suffix.lower() == ".ghz" or is_zip(p):
        _reject_container(p)
    try:
        with open(p, "rb") as fh:
            head = fh.read(HEAD_BYTES)
    except FileNotFoundError:
        raise GhxError(f"'{p}' does not exist. Check the path.") from None
    except IsADirectoryError:
        raise GhxError(f"'{p}' is a folder.") from None
    except OSError:
        head = b""   # let the XML parser report it, as before
    fmt = detect_format(head, p.suffix)
    if fmt == "binary" or (fmt == "" and p.suffix.lower() == ".gh"):
        if not allow_gh:
            raise GhxError(f"'{p}' is a binary .gh file, not XML. This command reads .ghx (XML) only: {GH_HINT}")
        return _load_binary(p)
    warnings = []
    if p.suffix.lower() == ".gh":
        warnings.append(f"'{p}' is named .gh but contains XML; it was read as .ghx.")
    try:
        root = ET.parse(p).getroot()
    except FileNotFoundError:
        raise GhxError(f"'{p}' does not exist. Check the path.") from None
    except IsADirectoryError:
        raise GhxError(f"'{p}' is a folder.") from None
    except ET.ParseError as exc:
        raise GhxError(f"'{p}' is not valid XML ({exc}). It may be truncated or not a .ghx file.") from None
    if root.tag != "Archive":
        raise GhxError(f"'{p}' is XML but not a Grasshopper archive (root element <{root.tag}>).")
    definition = _child(root, "Definition")
    if definition is None:
        raise GhxError(f"'{p}' has no Definition chunk; it is not a Grasshopper definition.")
    return root, definition, "ghx", warnings


def _load_binary(p: Path):
    try:
        root, warnings = read_gh_tree(p)
    except GhBinaryError as exc:
        raise GhxError(f"'{p}' could not be read as a binary .gh file ({exc}). "
                       f"The .gh reader is best-effort; {GH_HINT}") from None
    except IsADirectoryError:
        raise GhxError(f"'{p}' is a folder.") from None
    except OSError as exc:
        raise GhxError(f"'{p}' could not be read ({exc.strerror or exc}).") from None
    if root.get("name") != "Root":
        raise GhxError(f"'{p}' is a binary archive but not a Grasshopper definition (the root chunk is not "
                       "named Root).")
    definition = _child(root, "Definition")
    if definition is None:
        raise GhxError(f"'{p}' has no Definition chunk; it is not a Grasshopper definition.")
    if p.suffix.lower() != ".gh":
        warnings.insert(0, f"'{p}' contains a binary .gh archive, not XML; it was read as .gh.")
    return root, definition, "gh", warnings


def _reject_container(p: Path) -> None:
    """Always raises GhxError: a .ghz / zip is recognised and described, never parsed."""
    try:
        info = describe_zip(p)
    except FileNotFoundError:
        raise GhxError(f"'{p}' does not exist. Check the path.") from None
    except IsADirectoryError:
        raise GhxError(f"'{p}' is a folder.") from None
    except (zipfile.BadZipFile, OSError) as exc:
        raise GhxError(
            f"'{p}' is named .ghz but is not a readable zip archive ({exc}). It may be truncated. "
            "ghx-deps reads Grasshopper 1 .ghx only.") from None
    raise GhxError(ghz_message(p, info), detail={"container": info})


def read_manifest(path: str | Path) -> Manifest:
    root, definition, source_format, warnings = load_definition(path, allow_gh=True)
    m = Manifest(path=str(path), source_format=source_format, warnings=warnings)
    m.archive_version = _version(_items(root).get("ArchiveVersion"))
    m.grasshopper_version = _version(_items(definition).get("plugin_version"))

    libs = _child(definition, "GHALibraries")
    for lib in _subchunks(libs, "Library"):
        m.libraries.append(Library(
            name=_text(lib, "Name"), version=_text(lib, "Version"),
            assembly_version=_text(lib, "AssemblyVersion"),
            assembly_full_name=_text(lib, "AssemblyFullName"),
            author=_text(lib, "Author"), id=_text(lib, "Id")))
    m.libraries.sort(key=lambda x: (x.name.lower(), x.id))

    objects = _child(definition, "DefinitionObjects")
    for obj in _subchunks(objects, "Object"):
        name, guid = _text(obj, "Name"), _text(obj, "GUID")
        m.components[(name, guid)] += 1
        if name in SCRIPT_COMPONENT_NAMES:
            m.script_components[name] += 1
        if name == "Cluster":
            m.clusters += 1

    refs = set()
    for item in definition.iter("item"):
        if item.get("type_name") != "gh_string":
            continue
        value = (item.text or "").strip()
        if value and "\n" not in value and _ABS_PATH.match(value) and value.lower().endswith(FILE_EXTENSIONS):
            refs.add(value)
    m.file_references = sorted(refs)
    return m


def discover(paths) -> tuple[list[Path], list[Path]]:
    """(ghx files, gh files) under the given files/folders, sorted.

    ``ghx-deps`` reads both lists; the split is kept for callers that treat
    binary files differently.

    Folder scans also collect ``.ghz`` into the first list, so each one is reported
    as not read (with the reason) instead of being skipped silently.
    """
    ghx, gh = [], []
    for raw in paths:
        p = Path(raw)
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in (".ghx", ".ghz"):
                    ghx.append(f)
                elif f.is_file() and f.suffix.lower() == ".gh":
                    gh.append(f)
        elif p.suffix.lower() == ".gh":
            gh.append(p)
        else:
            ghx.append(p)
    return ghx, gh
