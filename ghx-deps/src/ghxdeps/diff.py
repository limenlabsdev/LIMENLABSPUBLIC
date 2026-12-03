"""Compare dependency inventories recorded in two Grasshopper definitions (.ghx, binary .gh or Grasshopper 2 .ghz).

Grasshopper 2 .ghz plug-ins are compared by their GH2 id: a plug-in present in both files with a
different version or name is one change ("plugin", before/after = version, or null when absent).
"""

import argparse
from collections import Counter
import json
import sys

from . import ghz
from .safetext import sanitize
from .manifest import GhxError, is_ghz, read_manifest

MIXED_NOTE = ("one file is a Grasshopper 2 .ghz and the other is not; their plug-ins use different id spaces "
              "and are never paired")


def inventory(manifest):
    records = Counter()
    for lib in manifest.libraries:
        if is_ghz(lib):
            continue
        key = ("library", lib.name, lib.id, lib.version, lib.assembly_version)
        records[key] += 1
    for (name, guid), count in manifest.components.items():
        records[("component", name, guid)] = count
    for (name, guid), count in manifest.cluster_scan.components.items():
        records[("cluster_component", name, guid)] = count
    for path in manifest.file_references:
        records[("file", path)] = 1
    return records


FIELDS = {
    "library": ("name", "id", "version", "assembly_version"),
    "component": ("name", "id"),
    "cluster_component": ("name", "id"),
    "file": ("path",),
    "plugin": ("gh2_id", "name", "core"),
}


def _plugins(manifest):
    """gh2_id -> (name, version, core) of a .ghz's plug-in rows (first row wins for a repeated id)."""
    out = {}
    for lib in manifest.libraries:
        if is_ghz(lib):
            out.setdefault(lib.gh2_id, (lib.name, lib.version, lib.core))
    return out


def compare(before, after):
    old, new = inventory(before), inventory(after)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        if old[key] != new[key]:
            kind, *values = key
            changes.append({"kind": kind, **dict(zip(FIELDS[kind], values)),
                            "before": old[key], "after": new[key]})
    pa, pb = _plugins(before), _plugins(after)
    for gid in sorted(pa.keys() | pb.keys()):
        a, b = pa.get(gid), pb.get(gid)
        if a == b:
            continue
        name, _ver, core = b or a
        change = {"kind": "plugin", "gh2_id": gid, "gh2_guid": ghz.guid_text(gid), "name": name, "core": core,
                  "before": a[1] if a else None, "after": b[1] if b else None}
        if a and b and a[0] != b[0]:
            change["name_before"] = a[0]
        if a and b and a[2] != b[2]:
            change["core_before"] = a[2]
        changes.append(change)
    return changes


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before")
    parser.add_argument("after")
    parser.add_argument("--json", action="store_true", help="emit a JSON array of changes")
    parser.add_argument("--check", action="store_true", help="return 1 for dependency changes")
    args = parser.parse_args(argv)
    try:
        before, after = read_manifest(args.before), read_manifest(args.after)
    except (GhxError, OSError) as exc:
        print(f"ghx-deps-diff: {sanitize(exc)}", file=sys.stderr)
        return 2
    for m in (before, after):
        for warning in m.warnings:
            print(f"ghx-deps-diff: warning: {sanitize(warning)}", file=sys.stderr)
    if (before.source_format == "ghz") != (after.source_format == "ghz"):
        print(f"ghx-deps-diff: note: {MIXED_NOTE}.", file=sys.stderr)
    changes = compare(before, after)
    if args.json:
        print(json.dumps(changes, indent=2))
    elif changes:
        for change in changes:
            kind = change["kind"]
            fields = " ".join(f"{key}={json.dumps(change[key])}" for key in FIELDS[kind])
            if kind == "plugin":
                b, a = change["before"] or "absent", change["after"] or "absent"
                extra = f" (name was {json.dumps(change['name_before'])})" if "name_before" in change else ""
                print(f"{kind} {fields}: {sanitize(b)} -> {sanitize(a)}{extra}")
                continue
            print(f"{kind} {fields}: {sanitize(change['before'])} -> {sanitize(change['after'])}")
    else:
        print("No dependency changes.")
    return 1 if args.check and changes else 0
