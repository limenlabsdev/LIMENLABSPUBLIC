"""Recognise Grasshopper files that ghx-deps cannot read, and say why.

ghx-deps reads the XML form of a Grasshopper 1 definition (``.ghx``). Two other
containers turn up next to ``.ghx`` files:

* binary ``.gh`` (GH1, GH_IO binary archive): not read.
* ``.ghz`` (Grasshopper 2): a zip archive. Its plug-in requirements are stored
  in an entry named ``Requirements.root``, which uses an undocumented binary
  format. ghx-deps lists the zip entries (from the zip's central directory;
  nothing is extracted or decompressed) and reports plainly that the
  requirements were not parsed.

Only the standard library is used.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06")  # local file header, empty-archive end record
REQUIREMENTS_ENTRY = "requirements.root"
MAX_LISTED = 100          # entry names copied into the report
MAX_ENTRIES = 100_000     # stop counting beyond this (hostile archives)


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


def describe_zip(path: str | Path) -> dict:
    """Facts about a zip container, read from its central directory only.

    Raises ``zipfile.BadZipFile`` (or ``OSError``) if it is not a readable zip.
    """
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
    all_files = [i for i in infos if not i.is_dir()]
    capped = len(all_files) > MAX_ENTRIES
    files = all_files[:MAX_ENTRIES]
    req = [i.filename for i in files if i.filename.replace("\\", "/").rsplit("/", 1)[-1].lower()
           == REQUIREMENTS_ENTRY]
    names = sorted(_clean(i.filename) for i in files)
    return {
        "format": "zip",
        "entry_count": len(files),
        "entry_count_capped": capped,
        "entries": names[:MAX_LISTED],
        "entries_truncated": len(names) > MAX_LISTED,
        "requirements_entry": _clean(req[0]) if req else None,
        "requirements_parsed": False,
    }


def ghz_message(p: Path, info: dict) -> str:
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
    return (f"'{p}' is {what}. {has}. ghx-deps reads Grasshopper 1 .ghx only and did not parse "
            "the requirements: no plug-in dependencies were read from this file.")
