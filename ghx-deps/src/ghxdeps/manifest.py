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

from . import ghz
from .container import describe_zip, ghz_message, is_zip
from .ghio_binary import GhBinaryError, Limits, detect_format, open_xml_clusters, read_gh_tree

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
    cluster_only: bool = False   # recorded only inside a cluster, not in the top-level GHALibraries
    # Grasshopper 2 .ghz rows only (``core`` is None for every .ghx/.gh row):
    gh2_id: str = ""                 # raw 16-byte id as 32 lower-case hex digits (identity key)
    core: bool | None = None         # True: shipped with Grasshopper
    object_types: int | None = None  # number of object type ids the plug-in contributed
    unknown_fields: tuple = ()       # (name, value) leaves this version does not interpret

    def to_dict(self) -> dict:
        d = {"name": self.name, "version": self.version, "assembly_version": self.assembly_version,
             "assembly_full_name": self.assembly_full_name, "author": self.author, "id": self.id}
        if self.cluster_only:   # additive key, present only when true
            d["cluster_only"] = True
        if is_ghz(self):        # additive keys, .ghz rows only
            d.update({"gh2_id": self.gh2_id, "gh2_guid": self.gh2_guid, "core": self.core,
                      "object_types": self.object_types})
            if self.unknown_fields:
                d["unknown_fields"] = {k: list(v) if isinstance(v, tuple) else v for k, v in self.unknown_fields}
        return d

    @property
    def gh2_guid(self) -> str:
        """``gh2_id`` as a GUID string in .NET byte order ("" for .ghx/.gh rows)."""
        return ghz.guid_text(self.gh2_id) if self.gh2_id else ""

    @property
    def display_version(self) -> str:
        return self.version or self.assembly_version or ""


def is_ghz(lib: Library) -> bool:
    """True for a plug-in row read from a Grasshopper 2 .ghz (different id space from .ghx/.gh)."""
    return lib.core is not None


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
    """De-duplication key: ('gh2', gh2_id, '') for a .ghz row; ('id', id, Name) when the library has
    an Id; else ('asm', Name, assembly)."""
    if is_ghz(lib):
        return ("gh2", lib.gh2_id, "")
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
class ClusterScan:
    """What was found inside cluster archives (``ClusterDocument``), all nesting levels together.

    ``enabled`` is False when clusters were not opened (``clusters=False``); then everything
    else is empty and the report says so. Top-level fields of the manifest are never changed
    by the scan except that cluster-only libraries and file paths are merged into the lists.
    """
    enabled: bool = False
    documents: int = 0                 # cluster archives opened
    max_depth: int = 0                 # deepest nesting level (0 = no clusters; 1 = a cluster in the definition)
    components: Counter = field(default_factory=Counter)          # (name, type guid) -> count inside clusters
    only_components: list = field(default_factory=list)           # (name, guid) seen only inside clusters
    script_components: Counter = field(default_factory=Counter)
    libraries: int = 0                 # libraries recorded inside clusters (before merging)
    only_libraries: int = 0            # of those, not in the top-level list (merged, flagged cluster_only)
    file_references: list[str] = field(default_factory=list)      # absolute paths found only inside clusters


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
    source_format: str = "ghx"   # "ghx" (XML), "gh" (binary, best-effort reader) or "ghz" (Grasshopper 2)
    warnings: list[str] = field(default_factory=list)
    cluster_scan: ClusterScan = field(default_factory=lambda: ClusterScan())
    ghz: dict | None = None        # .ghz only: archive_version, requirements_entry, requirements_count, document_parsed
    container: dict | None = None  # .ghz only: the zip facts from describe_zip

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
CLUSTER_HINT = ("The file is reported as not read because a cluster is part of the definition; "
                "--no-clusters reads only the top level (cluster contents are then not checked).")


def read_definition(path: str | Path, *, allow_gh: bool = False) -> tuple[ET.Element, ET.Element]:
    """(root, Definition chunk) of a .ghx; of a binary .gh too when ``allow_gh`` is true.

    Tools that have not been checked against binary input keep the default and
    reject .gh files with the long-standing message.
    """
    root, definition, _fmt, _warnings = load_definition(path, allow_gh=allow_gh)
    return root, definition


def load_definition(path: str | Path, *, allow_gh: bool = True, clusters: bool = False,
                    limits: Limits | None = None):
    """(root, Definition chunk, source format "ghx" | "gh", warnings). Raises GhxError.

    With ``clusters`` the ``ClusterDocument`` archives are opened and attached to their items
    as ``<cluster>`` elements (see ``ghio_binary.open_clusters``); one that cannot be read
    raises GhxError, so a definition is never reported as read when part of it was not.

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
        return _load_binary(p, clusters, limits)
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
    except (LookupError, ValueError) as exc:   # unknown/unusable encoding in the XML declaration (UnicodeError too)
        raise GhxError(f"'{p}' declares an XML encoding that cannot be read ({type(exc).__name__}).") from None
    if root.tag != "Archive":
        raise GhxError(f"'{p}' is XML but not a Grasshopper archive (root element <{root.tag}>).")
    definition = _child(root, "Definition")
    if definition is None:
        raise GhxError(f"'{p}' has no Definition chunk; it is not a Grasshopper definition.")
    if clusters:
        try:
            open_xml_clusters(root, limits=limits or Limits(), warnings=warnings)
        except GhBinaryError as exc:
            raise GhxError(f"'{p}' has a cluster that could not be read ({exc}). {CLUSTER_HINT}") from None
    return root, definition, "ghx", warnings


def _load_binary(p: Path, clusters: bool = False, limits: Limits | None = None):
    try:
        root, warnings = read_gh_tree(p, limits=limits or Limits(), clusters=clusters)
    except GhBinaryError as exc:
        raise GhxError(f"'{p}' could not be read as a binary .gh file ({exc}). "
                       f"The .gh reader is best-effort; {GH_HINT}"
                       + (f" {CLUSTER_HINT}" if "cluster" in str(exc) else "")) from None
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


def _describe_container(p: Path) -> dict:
    try:
        return describe_zip(p)
    except FileNotFoundError:
        raise GhxError(f"'{p}' does not exist. Check the path.") from None
    except IsADirectoryError:
        raise GhxError(f"'{p}' is a folder.") from None
    except (zipfile.BadZipFile, OSError) as exc:
        raise GhxError(
            f"'{p}' is named .ghz but is not a readable zip archive ({exc}). It may be truncated. "
            "Nothing was read from this file.") from None


def _reject_container(p: Path) -> None:
    """Always raises GhxError: commands other than ghx-deps describe a .ghz / zip, never parse it."""
    info = _describe_container(p)
    raise GhxError(ghz_message(p, info), detail={"container": info})


def _ghz_what(p: Path) -> str:
    return ("a Grasshopper 2 .ghz (zip archive)" if p.suffix.lower() == ".ghz"
            else "a zip archive, not XML (it may be a renamed Grasshopper 2 .ghz)")


PLUGINS_TXT_NAMED = 10


def _plugins_txt_note(entries: list[dict], total: int | None = None) -> str:
    """Error-message sentence for a Plugins.txt found instead of Requirements.root.

    Repeated rows (same GUID, version and name) are named and counted once; the JSON keeps every
    row. When the file has more matching rows than are kept, the message says so.
    """
    if not entries:
        return (' It has a Plugins.txt entry, but no line in the expected <id> (<version>) "<name>" form; '
                "its first lines are in the JSON report (for information only).")
    total = len(entries) if total is None else total
    distinct = ghz.distinct_plugins_txt_rows(entries)
    third = [e for e in distinct if not e["standard"]]
    pick = third or distinct
    shown = [f"{e['name'] or '(no name)'} {e['version']}".rstrip() for e in pick[:PLUGINS_TXT_NAMED]]
    more = len(pick) - len(shown)
    what = f"{len(third)} third-party: " if third else "all marked STANDARD (shipped with Grasshopper): "
    dups = len(entries) - len(distinct)
    count = f"{len(distinct)} plug-in(s)"
    if dups:
        count += f" ({len(entries)} rows, {dups} of them repeat an earlier row)"
    cut = ""
    if total > len(entries):
        count = f"at least {count}"
        cut = (f" Only the first {len(entries)} of its {total} matching rows were read "
               "(ghz.plugins_txt_entries_truncated in JSON).")
    return (f" Its Plugins.txt lists {count}, {what}" + ", ".join(shown)
            + (f" and {more} more" if more > 0 else "") + "." + cut + " That list is undocumented and was not "
            "checked as requirements; it is in the JSON report (ghz.plugins_txt_entries) for information only.")


def read_ghz(p: Path) -> Manifest:
    """Plug-in requirements of a Grasshopper 2 .ghz (Requirements.root only). Raises GhxError."""
    info = _describe_container(p)
    if info.get("entry_count_capped"):
        raise GhxError(ghz_message(p, info, reader=True), detail={"container": info})
    n = info["entry_count"]
    count = f"{n} entr{'y' if n == 1 else 'ies'}"
    try:
        req = ghz.read_requirements(p)
    except ghz.NoRequirements as exc:
        detail = {"container": info}
        entries = exc.plugins_txt_entries or []
        note = ""
        if exc.plugins_txt_error is not None:
            detail["ghz"] = {"plugins_txt": None, "plugins_txt_entries": None,
                             "plugins_txt_error": exc.plugins_txt_error}
            note = (f" It has a Plugins.txt entry, but it was not read: {exc.plugins_txt_error}. "
                    "No plug-in names were taken from it.")
        elif exc.plugins_txt is not None:
            total = exc.plugins_txt_rows if exc.plugins_txt_rows is not None else len(entries)
            distinct = ghz.distinct_plugins_txt_rows(entries)
            detail["ghz"] = {"plugins_txt": exc.plugins_txt, "plugins_txt_entries": entries,
                             "plugins_txt_entries_total": total,
                             "plugins_txt_entries_truncated": total > len(entries),
                             "plugins_txt_duplicate_rows": len(entries) - len(distinct)}
            note = _plugins_txt_note(entries, total)
        raise GhxError(
            f"'{p}' is {_ghz_what(p)} with {count} and no Requirements.root entry at the archive root: "
            "a Grasshopper 2 .ghz without a Requirements.root entry (saved before Grasshopper 2 recorded "
            "requirements, or not a Grasshopper 2 file); its plug-ins cannot be listed without opening it."
            + note, detail=detail) from None
    except ghz.GhzError as exc:
        raise GhxError(
            f"'{p}' is {_ghz_what(p)} whose Requirements.root could not be read: {exc}. The file may be "
            "damaged or saved by a newer Grasshopper 2 than this ghx-deps understands. ghx-deps did not "
            "parse the requirements: no plug-in dependencies were read from this file.",
            detail={"container": info}) from None
    except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, ValueError) as exc:
        raise GhxError(f"'{p}' is {_ghz_what(p)} that could not be read ({exc}). ghx-deps did not parse the "
                       "requirements: no plug-in dependencies were read from this file.",
                       detail={"container": info}) from None
    m = Manifest(path=str(p), source_format="ghz")
    m.libraries = [Library(name=x.name, version=x.version, assembly_version="", assembly_full_name="", author="",
                           id="", gh2_id=x.gh2_id, core=x.core, object_types=x.object_types,
                           unknown_fields=x.unknown_fields) for x in req.plugins]
    m.libraries.sort(key=lambda x: (bool(x.core), x.name.lower(), x.gh2_id))
    m.ghz = {"archive_version": req.archive_version, "requirements_entry": req.entry,
             "requirements_count": len(req.plugins), "document_parsed": False}
    m.container = {**info, "requirements_entry": req.entry, "requirements_parsed": True}
    return m


def _libraries(chunk) -> list[Library]:
    """The Library entries of a GHALibraries chunk's parent (a Definition or a cluster's Document)."""
    libs = _child(chunk, "GHALibraries")
    return [Library(
        name=_text(lib, "Name"), version=_text(lib, "Version"),
        assembly_version=_text(lib, "AssemblyVersion"),
        assembly_full_name=_text(lib, "AssemblyFullName"),
        author=_text(lib, "Author"), id=_text(lib, "Id")) for lib in _subchunks(libs, "Library")]


def _objects(chunk) -> list[tuple[str, str]]:
    """(Name, GUID) of every Object directly under a chunk's DefinitionObjects."""
    objects = _child(chunk, "DefinitionObjects")
    return [(_text(obj, "Name"), _text(obj, "GUID")) for obj in _subchunks(objects, "Object")]


def _file_refs(el) -> set[str]:
    """Absolute file paths in string items under ``el``, not looking inside attached clusters."""
    refs, stack = set(), [el]
    while stack:
        node = stack.pop()
        for child in node:
            if child.tag == "cluster":
                continue
            if child.tag == "item" and child.get("type_name") == "gh_string":
                value = (child.text or "").strip()
                if (value and "\n" not in value and _ABS_PATH.match(value)
                        and value.lower().endswith(FILE_EXTENSIONS)):
                    refs.add(value)
            stack.append(child)
    return refs


def _scan_clusters(definition: ET.Element, m: Manifest, top_refs: set[str]) -> None:
    """Fill ``m.cluster_scan`` from the ``<cluster>`` elements attached under ``definition``."""
    scan = m.cluster_scan
    scan.enabled = True
    top_components = set(m.components)
    top_ids = {identity(lib) for lib in m.libraries}
    inner_libs: dict[tuple, Library] = {}
    inner_refs: set[str] = set()
    for cl in definition.iter("cluster"):
        doc = cl[0]
        scan.documents += 1
        scan.max_depth = max(scan.max_depth, int(cl.get("depth", "1")))
        for name, guid in _objects(doc):
            scan.components[(name, guid)] += 1
            if name in SCRIPT_COMPONENT_NAMES:
                scan.script_components[name] += 1
        for lib in _libraries(doc):
            scan.libraries += 1
            inner_libs.setdefault(identity(lib), lib)
        inner_refs |= _file_refs(doc)
    scan.only_components = sorted(set(scan.components) - top_components)
    for key, lib in sorted(inner_libs.items(), key=lambda kv: (kv[1].name.lower(), kv[1].id)):
        if key not in top_ids:
            scan.only_libraries += 1
            m.libraries.append(Library(lib.name, lib.version, lib.assembly_version, lib.assembly_full_name,
                                       lib.author, lib.id, cluster_only=True))
    m.libraries.sort(key=lambda x: (x.name.lower(), x.id))
    scan.file_references = sorted(inner_refs - top_refs)
    m.file_references = sorted(top_refs | inner_refs)


def read_manifest(path: str | Path, *, clusters: bool = True, limits: Limits | None = None) -> Manifest:
    """Dependencies of a .ghx or .gh. With ``clusters`` (default) cluster archives are opened too:
    libraries and file paths found only inside clusters are merged into ``libraries`` (flagged
    ``cluster_only``) and ``file_references``; ``cluster_scan`` summarises the rest. A cluster
    that cannot be read raises GhxError. ``clusters=False`` reads the top level only."""
    p = Path(path)
    if p.suffix.lower() == ".ghz" or is_zip(p):
        return read_ghz(p)
    root, definition, source_format, warnings = load_definition(path, allow_gh=True, clusters=clusters, limits=limits)
    m = Manifest(path=str(path), source_format=source_format, warnings=warnings)
    m.archive_version = _version(_items(root).get("ArchiveVersion"))
    m.grasshopper_version = _version(_items(definition).get("plugin_version"))

    m.libraries = _libraries(definition)
    m.libraries.sort(key=lambda x: (x.name.lower(), x.id))

    for name, guid in _objects(definition):
        m.components[(name, guid)] += 1
        if name in SCRIPT_COMPONENT_NAMES:
            m.script_components[name] += 1
        if name == "Cluster":
            m.clusters += 1

    top_refs = _file_refs(definition)
    m.file_references = sorted(top_refs)
    if clusters:
        _scan_clusters(definition, m, top_refs)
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
