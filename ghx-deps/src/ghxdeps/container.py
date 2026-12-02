"""Recognise Grasshopper files that ghx-deps cannot read, and say why.

ghx-deps reads Grasshopper 1 definitions: the XML form (``.ghx``) and, with a
best-effort reader (``ghio_binary``), the binary form (``.gh``). Another
container turns up next to them:

* ``.ghz`` (Grasshopper 2): a zip archive. Its plug-in requirements are stored
  in an entry named ``Requirements.root``. This module lists the zip entries
  (from the zip's central directory; nothing is extracted or decompressed).
  ``ghx-deps`` and ``ghx-deps-diff`` then read the requirements with
  ``ghxdeps.ghz``; the other commands report plainly that they were not parsed.

The central directory is walked one record at a time rather than loaded
whole (``zipfile.ZipFile`` reads all of it and builds an object per entry).
Memory stays bounded whatever the archive declares: one record is held at a
time, only the ``MAX_LISTED`` names that are reported are kept, and the walk
stops after ``MAX_ENTRIES`` file entries. The directory is located the way
``zipfile`` locates it (end record position minus directory size, zip64 end
record when present). Names are decoded from the record itself: UTF-8 when the
archive says so (flag bit 11), otherwise cp437. Unlike Python 3.12+'s zipfile,
the Info-ZIP Unicode Path extra field is not applied, so the report is the
same on every Python version.

Only the standard library is used.
"""

from __future__ import annotations

import bisect
import struct
import zipfile
from pathlib import Path

ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")  # local file header, empty-archive end record
REQUIREMENTS_ENTRY = "requirements.root"
MAX_LISTED = 100          # entry names copied into the report
MAX_ENTRIES = 100_000     # stop counting beyond this (hostile archives)

_END = struct.Struct("<4s4H2LH")          # end of central directory record
_END_SIG = b"PK\x05\x06"
_MAX_COMMENT = 0xFFFF
_Z64_LOCATOR = struct.Struct("<4sLQL")    # zip64 end of central directory locator
_Z64_LOCATOR_SIG = b"PK\x06\x07"
_Z64_END = struct.Struct("<4sQ2H2L4Q")    # zip64 end of central directory record
_Z64_END_SIG = b"PK\x06\x06"
_RECORD = struct.Struct("<4s4B4HL2L5H2L")  # central directory file header
_RECORD_SIG = b"PK\x01\x02"
_UTF8_FLAG = 0x800


def is_zip(path: str | Path) -> bool:
    """True if the file starts with a zip signature. Missing/unreadable files -> False."""
    try:
        with open(path, "rb") as fh:
            return fh.read(4) in ZIP_MAGIC
    except OSError:
        return False


def _clean(name: str) -> str:
    """Entry names are untrusted: drop control characters before they reach a report."""
    return "".join(ch if ch.isprintable() else "?" for ch in name)


def _find_end(fh, size: int) -> tuple[int, tuple]:
    """Position and fields of the end-of-central-directory record.

    An end record counts only if its comment runs exactly to end of file, so an
    end signature inside the comment is not mistaken for it. If none fits
    exactly, the last complete end record is used (zipfile tolerates trailing
    bytes the same way).
    """
    tail_len = min(size, _END.size + _MAX_COMMENT)
    fh.seek(size - tail_len)
    tail = fh.read(tail_len)
    fallback = None
    i = len(tail)
    while True:
        i = tail.rfind(_END_SIG, 0, i)
        if i < 0:
            break
        if i + _END.size <= len(tail):
            fields = _END.unpack_from(tail, i)
            if i + _END.size + fields[7] == len(tail):
                return size - tail_len + i, fields
            if fallback is None:
                fallback = (size - tail_len + i, fields)
    if fallback is None:
        raise zipfile.BadZipFile("File is not a zip file")
    return fallback


def _directory_span(fh, size: int) -> tuple[int, int]:
    """(start, end) byte positions of the central directory."""
    end_pos, fields = _find_end(fh, size)
    dir_size, dir_end = fields[5], end_pos
    if end_pos >= _Z64_LOCATOR.size:
        fh.seek(end_pos - _Z64_LOCATOR.size)
        loc = fh.read(_Z64_LOCATOR.size)
        if loc[:4] == _Z64_LOCATOR_SIG:
            rec_pos = end_pos - _Z64_LOCATOR.size - _Z64_END.size
            if rec_pos < 0:
                raise zipfile.BadZipFile("Corrupt zip64 end of central directory")
            fh.seek(rec_pos)
            rec = fh.read(_Z64_END.size)
            if len(rec) != _Z64_END.size or rec[:4] != _Z64_END_SIG:
                raise zipfile.BadZipFile("Corrupt zip64 end of central directory")
            dir_size, dir_end = _Z64_END.unpack(rec)[8], rec_pos
    start = dir_end - dir_size
    if start < 0:
        raise zipfile.BadZipFile("Central directory size is larger than the file")
    return start, dir_end


def _walk_directory(fh, start: int, end: int):
    """Yield entry names from the central directory, one record at a time."""
    fh.seek(start)
    pos = start
    while pos < end:
        head = fh.read(_RECORD.size)
        if len(head) != _RECORD.size or head[:4] != _RECORD_SIG:
            raise zipfile.BadZipFile("Bad magic number for central directory")
        rec = _RECORD.unpack(head)
        flags, name_len, extra_len, comment_len = rec[5], rec[12], rec[13], rec[14]
        raw = fh.read(name_len)
        pos += _RECORD.size + name_len + extra_len + comment_len
        if len(raw) != name_len or pos > end:
            raise zipfile.BadZipFile("Truncated central directory")
        fh.seek(extra_len + comment_len, 1)
        name = raw.decode("utf-8" if flags & _UTF8_FLAG else "cp437", errors="replace")
        yield name.split("\0", 1)[0]


def describe_zip(path: str | Path) -> dict:
    """Facts about a zip container, read from its central directory only.

    Memory use does not depend on the size of the directory (see module notes).
    Raises ``zipfile.BadZipFile`` (or ``OSError``) if it is not a readable zip.
    """
    count, capped, requirements = 0, False, None
    listed: list[str] = []                  # the MAX_LISTED + 1 smallest names, sorted
    with open(path, "rb") as fh:
        size = fh.seek(0, 2)
        start, end = _directory_span(fh, size)
        for name in _walk_directory(fh, start, end):
            if name.endswith("/"):
                continue
            if count == MAX_ENTRIES:
                capped = True
                break
            count += 1
            if requirements is None and \
                    name.replace("\\", "/").rsplit("/", 1)[-1].lower() == REQUIREMENTS_ENTRY:
                requirements = name
            shown = _clean(name)
            if len(listed) <= MAX_LISTED or shown < listed[-1]:
                bisect.insort(listed, shown)
                del listed[MAX_LISTED + 1:]
    return {
        "format": "zip",
        "entry_count": count,
        "entry_count_capped": capped,
        "entries": listed[:MAX_LISTED],
        "entries_truncated": count > MAX_LISTED,
        "requirements_entry": _clean(requirements) if requirements is not None else None,
        "requirements_parsed": False,
    }


def ghz_message(p: Path, info: dict, *, reader: bool = False) -> str:
    """Why a .ghz / zip was not read. ``reader`` is True when ghx-deps itself (which reads .ghz) gave up."""
    n = info["entry_count"]
    count = f"at least {n} entries" if info.get("entry_count_capped") else f"{n} entr{'y' if n == 1 else 'ies'}"
    if info["requirements_entry"]:
        has = (f"It has {count}, including {info['requirements_entry']}, "
               "where Grasshopper 2 stores plug-in requirements in an undocumented binary format")
    else:
        has = (f"It has {count} and no Requirements.root entry, "
               "so it may not be a Grasshopper 2 definition")
    what = ("a Grasshopper 2 .ghz (zip archive)" if p.suffix.lower() == ".ghz"
            else "a zip archive, not XML (it may be a renamed Grasshopper 2 .ghz)")
    if reader:
        return (f"'{p}' is {what}. {has}. It has more entries than ghx-deps counts ({MAX_ENTRIES}), so ghx-deps "
                "did not parse the requirements: no plug-in dependencies were read from this file.")
    return (f"'{p}' is {what}. {has}. This command does not read .ghz files and read nothing from this one; "
            "run ghx-deps on it to list its plug-in requirements.")
