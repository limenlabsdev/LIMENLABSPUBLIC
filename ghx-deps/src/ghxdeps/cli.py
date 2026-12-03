"""ghx-deps PATH... [--format md|json] [--allow NAME] [--allowlist FILE] [--yak] [--installed FILE] [--fail-on ...]"""

from __future__ import annotations

import argparse
import codecs
import json
import math
import re
import sys
import urllib.parse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from . import TOOL_NAME, __version__
from .ghio_binary import READER
from .manifest import (NULL_ID, GhxError, Library, Manifest, assembly_name, discover, display_name, identity,
                       is_ghz, match_keys, read_manifest)
from .readiness import NOTE, is_bundled, resolve, result_record
from .safetext import json_text, md_cell, md_code, sanitize
from .yak import DEFAULT_SOURCE, YakClient, urllib_opener

DASH = "\u2014"

EPILOG = f"""\
examples:
  {TOOL_NAME} facade.ghx
  {TOOL_NAME} definitions/ --format json --output deps.json
  {TOOL_NAME} definitions/ --allowlist office-plugins.txt     (CI gate)
  {TOOL_NAME} definitions/ --yak                              (Rhino 9 builds on Yak; uses the network)
  {TOOL_NAME} facade.ghx --installed my-plugins.txt --fail-on missing   (offline pre-open check)

--yak sends each plug-in's Id and name to the Yak server. Statuses describe
published builds, not tested compatibility.

exit codes:
  0  all files read; no --fail-on condition hit (an allowlist implies --fail-on not-allowed)
  1  all files read; a --fail-on condition hit (e.g. a library not on the allowlist)
  2  a file could not be read (e.g. a damaged .gh, a Grasshopper 2 .ghz without a
     readable Requirements.root), bad arguments, or a Yak lookup failed for a
     library that a --fail-on condition depends on

binary .gh files are read with a best-effort reader; if one cannot be read
completely it is reported as not read (exit 2), never as a partial result.
Clusters (in .gh and .ghx) are opened too, and the plug-ins they use are merged
into the report; a cluster that cannot be opened makes the file not read (exit 2),
because a gate must not pass on a definition that was only partly checked.
--no-clusters restores the top-level-only reading.

Grasshopper 2 .ghz files: the plug-in requirements Grasshopper 2 stores in
Requirements.root are read (components, scripts and file paths are not).
Plug-ins shipped with Grasshopper ("core") are never reported as missing or
not allowed; --yak looks up the others by display name; --installed is not
applied to .ghz plug-ins.
"""
FAIL_ON_RE = re.compile(r"^(not-allowed|missing|not-found|no-rh(\d+)-build)$")


# Checked in this order: the UTF-16 LE BOM is a prefix of the UTF-32 LE BOM.
_BOMS = ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF32_LE, "utf-32-le"), (codecs.BOM_UTF32_BE, "utf-32-be"),
         (codecs.BOM_UTF16_LE, "utf-16-le"), (codecs.BOM_UTF16_BE, "utf-16-be"))
NULL_ID_NOTE = ("{where} lists the null Id, which matches no library; list the assembly name instead "
                "(e.g. GhPython).")


def _decode_list(data: bytes) -> str:
    """Decode a list file by its byte-order mark (UTF-8/32/16); without one, strict UTF-8."""
    for bom, codec in _BOMS:
        if data.startswith(bom):
            return data[len(bom):].decode(codec)
    return data.decode("utf-8")


def _read_name_list(path: str, what: str) -> tuple[list[str], list[int]]:
    """(entries, line numbers that list the null Id). One name or Id per line; '#' starts a comment.

    Null-Id lines are not returned as entries: the null Id never matches a library.
    """
    try:
        data = Path(path).read_bytes()
    except OSError as exc:
        raise GhxError(f"{what} '{path}' could not be read ({exc.strerror}).") from None
    try:
        text = _decode_list(data)
    except UnicodeDecodeError:
        raise GhxError(f"{what} '{path}' is not UTF-8 or UTF-16 text. "
                       "Save it as UTF-8 (PowerShell: -Encoding utf8).") from None
    names, null_lines = [], []
    for n, line in enumerate(text.splitlines(), start=1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.lower() == NULL_ID:
            null_lines.append(n)
        else:
            names.append(line)
    return names, null_lines


def _load_list(path: str, what: str) -> set[str]:
    """Lower-cased entries of a list file; one stderr note per null-Id line."""
    names, null_lines = _read_name_list(path, what)
    for n in null_lines:
        sys.stderr.write(NULL_ID_NOTE.format(where=f"{sanitize(path)}: line {n}") + "\n")
    return {x.lower() for x in names}


def _load_allow(args) -> set[str] | None:
    raw = list(args.allow or [])
    allow = set()
    if any(a.strip().lower() == NULL_ID for a in raw):
        sys.stderr.write(NULL_ID_NOTE.format(where="--allow") + "\n")
    allow |= {a.strip().lower() for a in raw} - {NULL_ID, ""}
    if args.allowlist:
        allow |= _load_list(args.allowlist, "Allowlist")
    if not raw and not args.allowlist:
        return None
    return allow


def _make_opener():
    """The HTTP opener for --yak (tests replace this)."""
    return urllib_opener


def _check_args(args) -> set[str]:
    """Validate the readiness flags; return the --fail-on set. Raises GhxError (exit 2)."""
    fail_on = set()
    for cond in args.fail_on or []:
        m = FAIL_ON_RE.match(cond)
        if not m:
            raise GhxError(f"Unknown --fail-on condition '{cond}'. Use not-allowed, missing, not-found "
                           f"or no-rh{args.target_rhino}-build.")
        if m.group(2) and int(m.group(2)) != args.target_rhino:
            raise GhxError(f"--fail-on {cond} does not match --target-rhino {args.target_rhino}.")
        fail_on.add("no-build" if m.group(2) else cond)
    if "missing" in fail_on and not args.installed:
        raise GhxError("--fail-on missing needs --installed FILE.")
    if fail_on & {"not-found", "no-build"} and not args.yak:
        raise GhxError("--fail-on not-found / no-rhN-build need --yak.")
    yak_only = [f for f, v in (("--yak-offline", args.yak_offline), ("--yak-cache", args.yak_cache),
                               ("--yak-prerelease", args.yak_prerelease), ("--platform", args.platform),
                               ("--yak-source", args.yak_source)) if v]
    if yak_only and not args.yak:
        raise GhxError(f"{', '.join(yak_only)} need --yak.")
    if args.yak_offline and not args.yak_cache:
        raise GhxError("--yak-offline needs --yak-cache DIR.")
    if not 1 <= args.target_rhino <= 99:
        raise GhxError("--target-rhino must be a Rhino major version from 1 to 99.")
    if not math.isfinite(args.yak_max_age) or args.yak_max_age < 0:
        raise GhxError(f"--yak-max-age must be a finite number of hours, 0 or more (got {args.yak_max_age}).")
    if args.yak_source is not None:
        u = urllib.parse.urlsplit(args.yak_source)
        if u.scheme not in ("https", "http") or not u.hostname:
            raise GhxError(f"--yak-source '{args.yak_source}' must be an https:// (or http:// for a local "
                           "mirror) URL with a host.")
    if args.yak and args.yak_cache:
        _check_cache_dir(Path(args.yak_cache), offline=args.yak_offline)
    return fail_on


def _probe_writable(d: Path) -> None:
    """Create and remove a probe file in ``d`` (raises OSError if that is not possible)."""
    probe = d / ".ghx-deps-write-probe"
    probe.write_bytes(b"")
    probe.unlink()


def _check_cache_dir(d: Path, offline: bool) -> None:
    if d.exists() and not d.is_dir():
        raise GhxError(f"--yak-cache '{d}' is not a writable directory (it is a file).")
    if offline:
        if not d.is_dir():
            raise GhxError(f"--yak-cache '{d}' does not exist; --yak-offline needs a cache from an earlier run.")
        return
    try:
        d.mkdir(parents=True, exist_ok=True)
        _probe_writable(d)
    except OSError as exc:
        raise GhxError(f"--yak-cache '{d}' is not a writable directory ({exc.strerror or exc}).") from None


def _readiness(results, args, installed: set[str] | None = None) -> dict:
    """De-duplicated libraries across files (by :func:`identity`), with Yak and/or installed status."""
    seen: dict[tuple, tuple[Library, list[str], set[str]]] = {}
    for m in results:
        for lib in m.libraries:
            entry = seen.setdefault(identity(lib), (lib, [], set()))
            entry[1].append(m.path)
            entry[2].add(assembly_name(lib))
    client = None
    if args.yak:
        client = YakClient(source=args.yak_source or DEFAULT_SOURCE, cache_dir=args.yak_cache,
                           max_age_hours=args.yak_max_age, offline=args.yak_offline, opener=_make_opener())
    libs = []
    installed_note = ("--installed is not applied to Grasshopper 2 .ghz plug-ins (their ids cannot be matched "
                      "against an installed list)")
    order = sorted(seen.items(), key=lambda kv: (display_name(kv[1][0]).lower(), kv[1][0].id.lower(), kv[0]))
    for _, (lib, used_by, asms) in order:
        asms = sorted(asms - {""})
        if is_ghz(lib):
            if lib.core:
                rec = result_record(lib, assemblies=asms, status="core")   # shipped with Grasshopper: no request
            elif client is not None:
                rec = resolve(lib, client, target=args.target_rhino, prerelease=args.yak_prerelease,
                              platform=args.platform, assemblies=asms)
                if rec["match"] == "name":
                    rec["yak_match"] = "name"   # display name, not a Yak package name
            else:
                rec = result_record(lib, assemblies=asms)
            rec.update({"gh2_id": lib.gh2_id, "gh2_guid": lib.gh2_guid, "core": lib.core, "installed": None})
            if installed is not None:
                rec["installed_note"] = installed_note
            rec["used_by"] = sorted(set(used_by))
            libs.append(rec)
            continue
        if client is not None:
            rec = resolve(lib, client, target=args.target_rhino, prerelease=args.yak_prerelease,
                          platform=args.platform, assemblies=asms)
        else:
            bundled = is_bundled(lib) or any(is_bundled(Library("", "", "", a, "", "")) for a in asms)
            rec = result_record(lib, assemblies=asms, status="bundled" if bundled else None)
        rec["installed"] = None
        if installed is not None:
            rec["installed"] = rec["status"] == "bundled" or bool(match_keys(lib, asms) & installed)
        rec["used_by"] = sorted(set(used_by))
        libs.append(rec)
    return {
        "target_rhino": args.target_rhino,
        "source": (args.yak_source or DEFAULT_SOURCE) if args.yak else None,
        "queried_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if args.yak else None,
        "offline": bool(args.yak_offline),
        "yak": bool(args.yak),
        "note": NOTE.format(n=args.target_rhino),
        "libraries": libs,
    }


def _readiness_md(rd) -> list[str]:
    n = rd["target_rhino"]
    counts = Counter(r["status"] for r in rd["libraries"] if r["status"])
    L = [f"## Readiness (Rhino {n})", "", rd["note"], ""]
    if rd["yak"]:
        L += [f"Yak source: {sanitize(rd['source'])}. " + ("Offline: answers come from the local cache only; nothing was sent."
              if rd["offline"] else "--yak sends each plug-in's Id and name to this server; file paths and "
              "definition contents are not sent."), ""]
        L += ["Statuses: " + (", ".join(f"{c} {s}" for s, c in sorted(counts.items())) or "none") + ".", ""]
    missing = [r for r in rd["libraries"] if r["installed"] is False]
    if any(r["installed"] is not None for r in rd["libraries"]):
        L += [(f"Not in the installed list: {', '.join(sanitize(r['name'] or r['assembly'] or r['id']) for r in missing)}."
               if missing else "Every library is in the installed list or ships with Rhino."), ""]
    L += [f"| Library | Id | Yak package | Match | Status | Rhino {n} build | Platforms | Installed | Used by |",
          "|---|---|---|---|---|---|---|---|---|"]
    for r in rd["libraries"]:
        b = r["target_build"] or {}
        plat = md_cell(", ".join(b.get("platforms", []))) or DASH
        if "platform_covered" in b:
            plat += " (requested platform covered)" if b["platform_covered"] else " (requested platform not covered)"
        build = (md_cell(f"{b['version']} ({', '.join(b['rhino_versions'])}"
                         f"{', pre-release' if b['prerelease'] else ''})") if b else DASH)
        status = r["status"] or DASH
        if r["error"]:
            status += f": {r['error']}"
        status = md_cell(status)
        inst = DASH if r["installed"] is None else ("yes" if r["installed"] else "**no**")
        L.append(f"| {md_cell(r['name'] or r['assembly'] or '(no name)')} | {md_cell(r['id'])} | "
                 f"{md_cell(', '.join(r['packages'])) or DASH} | "
                 f"{md_cell(r['match']) or DASH} | {status} | {build} | {plat} | {inst} | {len(r['used_by'])} file(s) |")
    L.append("")
    return L


def _readiness_line(m: Manifest, rd) -> list[str]:
    by_path = [r for r in rd["libraries"] if m.path in r["used_by"]]
    if not by_path:
        return []
    parts = []
    for r in by_path:
        bits = [r["status"]] if r["status"] else []
        if r["installed"] is not None:
            bits.append("installed" if r["installed"] else "not installed")
        parts.append(f"{sanitize(r['name'] or r['assembly'] or r['id'])} {' / '.join(bits) or DASH}")
    return [f"Readiness (Rhino {rd['target_rhino']}): " + "; ".join(parts) + ".", ""]


def _exit_for(results, allow, rd, fail_on) -> int:
    hit = False
    if allow is not None and any(_not_allowed(m, allow) for m in results):
        hit = True
    if rd is None:
        return 1 if hit else 0
    libs = rd["libraries"]
    if "missing" in fail_on and any(r["installed"] is False for r in libs):
        hit = True
    target_ok = {f"rh{rd['target_rhino']}_build", "bundled", "core"}
    for cond, bad in (("no-build", lambda r: r["status"] not in target_ok),
                      ("not-found", lambda r: r["status"] == "not_found")):
        if cond not in fail_on:
            continue
        if any(r["status"] == "lookup_failed" for r in libs):
            return 2  # the check could not be completed; it must not pass silently
        if any(bad(r) for r in libs):
            hit = True
    return 1 if hit else 0


def _not_allowed(m: Manifest, allow: set[str] | None):
    if allow is None:
        return []
    return [lib for lib in m.libraries if lib.core is not True and not match_keys(lib) & allow]


def _md_source_line(results) -> str:
    """Where the listed libraries come from, for the kinds of file in this report."""
    kinds = {m.source_format == "ghz" for m in results}
    if not kinds:
        return "No file was read, so no plug-ins or libraries are listed; the reason for each file is below."
    if kinds == {True}:
        return ("Plug-ins are those each Grasshopper 2 .ghz records in its Requirements.root entry; "
                "the document itself is not read.")
    if kinds == {True, False}:
        return ("Libraries are those each .ghx/.gh records in its GHALibraries list and, for Grasshopper 2 "
                ".ghz files, the plug-ins in Requirements.root; components (.ghx/.gh only) are counted by name.")
    return "Libraries are those the definition records in its GHALibraries list; components are counted by name."


def _md(results, errors, allow, rd=None) -> str:
    libs_all: dict[tuple[str, str], set[str]] = {}
    for m in results:
        for lib in m.libraries:
            libs_all.setdefault((display_name(lib), lib.display_version), set()).add(m.path)
    L = [f"{len(results)} definition(s) read, {len(errors)} not read. "
         f"{len(libs_all)} distinct plug-in library version(s).", "",
         f"{TOOL_NAME} {__version__}. " + _md_source_line(results), ""]
    if libs_all:
        L += ["## Plug-in libraries (all files)", "", "| Library | Version | Used by |", "|---|---|---|"]
        for (name, ver), files in sorted(libs_all.items(), key=lambda kv: (kv[0][0].lower(), kv[0][1])):
            L.append(f"| {md_cell(name or '(no name)')} | {md_cell(ver) or DASH} | {len(files)} file(s) |")
        L.append("")
    if rd is not None:
        L += _readiness_md(rd)
    for m in results:
        if m.source_format == "ghz":
            L += _ghz_md(m, allow, rd)
            continue
        binary = " (binary .gh, best-effort reader)" if m.source_format == "gh" else ""
        L += [f"## {sanitize(m.path)}{binary}", "",
              f"Saved with Grasshopper {sanitize(m.grasshopper_version) or 'unknown'}. "
              f"{m.object_count} top-level object(s), {len(m.components)} distinct.", ""]
        if m.libraries:
            L += ["| Library | Version | Author | Id |", "|---|---|---|---|"]
            for lib in m.libraries:
                tag = " (only inside clusters)" if lib.cluster_only else ""
                L.append(f"| {md_cell(display_name(lib))}{tag} | {md_cell(lib.display_version) or DASH} | "
                         f"{md_cell(lib.author) or DASH} | {md_cell(lib.id)} |")
        else:
            L.append("No plug-in libraries recorded.")
        L.append("")
        if m.warnings:
            L += [f"Warning: {sanitize(w)}" for w in m.warnings] + [""]
        if rd is not None:
            L += _readiness_line(m, rd)
        bad = _not_allowed(m, allow)
        if bad:
            L += ["Not on the allowlist: " + ", ".join(sorted(sanitize(display_name(b)) for b in bad)) + ".", ""]
        if m.script_components:
            L += ["Script components: " + ", ".join(f"{sanitize(n)} x{c}" for n, c in sorted(m.script_components.items()))
                  + ". Their code may import further libraries that are not listed above.", ""]
        cs = m.cluster_scan
        if not cs.enabled and m.clusters:
            L += [f"Clusters: {m.clusters}. Cluster contents were not read (--no-clusters), so plug-ins used "
                  "only inside clusters are not listed.", ""]
        elif cs.documents:
            L += [f"Clusters: {cs.documents} cluster archive(s) opened, nested up to {cs.max_depth} level(s); "
                  f"{sum(cs.components.values())} object(s) inside, {len(cs.only_components)} distinct "
                  f"component(s) not used at the top level, {cs.only_libraries} plug-in librar"
                  f"{'y' if cs.only_libraries == 1 else 'ies'} recorded only inside clusters"
                  + (" (listed above)" if cs.only_libraries else "") + ". A cluster records no plug-in list "
                  "of its own in every file, so a plug-in used only inside a cluster may still be missing.", ""]
            if cs.script_components:
                L += ["Script components inside clusters: " + ", ".join(
                    f"{sanitize(n)} x{c}" for n, c in sorted(cs.script_components.items())) + ".", ""]
        elif m.clusters:
            L += [f"Clusters: {m.clusters}.", ""]
        if m.file_references:
            L += ["Absolute file paths found in the definition:", ""] + [f"- {md_code(r)}" for r in m.file_references] + [""]
    for path, msg, _detail in errors:
        L += [f"## {sanitize(path)}", "", f"Not read: {sanitize(msg)}", ""]
    return "\n".join(L)


def _ghz_md(m: Manifest, allow, rd) -> list[str]:
    def row(lib):
        objs = DASH if lib.object_types is None else str(lib.object_types)
        return (f"| {md_cell(lib.name or '(no name)')} | {md_cell(lib.version) or DASH} | "
                f"{'yes' if lib.core else 'no'} | {objs} | {md_cell(lib.gh2_guid or lib.gh2_id)} |")
    third = [lib for lib in m.libraries if not lib.core]
    core = [lib for lib in m.libraries if lib.core]
    head = ["| Plug-in | Version | Core | Object types | GH2 id (GUID) |", "|---|---|---|---|---|"]
    L = [f"## {sanitize(m.path)} (Grasshopper 2 .ghz, Requirements.root)", "",
         f"{len(m.libraries)} plug-in requirement(s) recorded: {len(third)} third-party, {len(core)} shipped with "
         "Grasshopper. Only the requirements entry is read; Document.root is not read, so components, scripts, "
         "clusters and file paths are not listed.", ""]
    if third:
        L += ["Third-party plug-ins:", ""] + head + [row(x) for x in third] + [""]
    elif m.libraries:
        L += ["No third-party plug-ins recorded.", ""]
    else:
        L += ["No plug-in requirements recorded.", ""]
    if core:
        L += ["Shipped with Grasshopper (never reported as missing):", ""] + head + [row(x) for x in core] + [""]
    if rd is not None:
        L += _readiness_line(m, rd)
    bad = _not_allowed(m, allow)
    if bad:
        L += ["Not on the allowlist: " + ", ".join(sorted(sanitize(display_name(b)) for b in bad)) + ".", ""]
    return L


def _file_json(m: Manifest, allow) -> dict:
    d = {
        "path": m.path, "grasshopper_version": m.grasshopper_version, "archive_version": m.archive_version,
        "libraries": [lib.to_dict() for lib in m.libraries],
        "not_allowed": sorted(display_name(b) for b in _not_allowed(m, allow)),
        "object_count": m.object_count,
        "components": [{"name": n, "guid": g, "count": c}
                       for (n, g), c in sorted(m.components.items(), key=lambda kv: (-kv[1], kv[0]))],
        "script_components": dict(sorted(m.script_components.items())),
        "clusters": m.clusters,
        "file_references": m.file_references,
        "cluster_scan": {
            "enabled": m.cluster_scan.enabled,
            "documents": m.cluster_scan.documents,
            "max_depth": m.cluster_scan.max_depth,
            "object_count": sum(m.cluster_scan.components.values()),
            "components": [{"name": n, "guid": g, "count": c} for (n, g), c in
                           sorted(m.cluster_scan.components.items(), key=lambda kv: (-kv[1], kv[0]))],
            "cluster_only_components": [{"name": n, "guid": g} for n, g in m.cluster_scan.only_components],
            "script_components": dict(sorted(m.cluster_scan.script_components.items())),
            "libraries": m.cluster_scan.libraries,
            "cluster_only_libraries": m.cluster_scan.only_libraries,
            "cluster_only_file_references": m.cluster_scan.file_references,
        },
        "source_format": m.source_format,
        "warnings": list(m.warnings),
        **({"reader": dict(READER)} if m.source_format == "gh" else {}),
    }
    if m.source_format == "ghz":   # additive keys, .ghz files only
        d.update({"format": "ghz", "ghz": dict(m.ghz or {}), "container": dict(m.container or {})})
    return d


def _json(results, errors, allow, rd=None) -> str:
    doc = {"tool": TOOL_NAME, "tool_version": __version__}
    if any(m.source_format == "ghz" for m in results):
        doc["schema_version"] = "1.2"   # .ghz keys added; files without .ghz keep the 1.1 / no-version rule
    elif rd is not None:
        doc["schema_version"] = "1.1"
    if rd is not None:
        doc["readiness"] = rd
    doc.update({
        "files": [_file_json(m, allow) for m in results],
        "errors": [{"path": p, "message": msg, **(detail or {})} for p, msg, detail in errors],
    })
    return json_text(json.dumps(doc, indent=2, ensure_ascii=False)) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog=TOOL_NAME, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description="List the plug-ins, components and file paths a Grasshopper .ghx or .gh "
                                             "needs,\nor the plug-in requirements of a Grasshopper 2 .ghz, without Rhino.")
    ap.add_argument("paths", nargs="+", metavar="PATH", help=".ghx, .gh or .ghz file, or folder (searched recursively)")
    ap.add_argument("--format", choices=("md", "json"), default="md")
    ap.add_argument("--output", metavar="FILE")
    ap.add_argument("--no-clusters", action="store_true",
                    help="do not open cluster archives (reads the top level only, as ghx-deps 0.2.x did); "
                         "by default a cluster that cannot be read makes the file 'not read' (exit 2)")
    ap.add_argument("--allow", action="append", metavar="NAME_OR_ID", help="allowed library name, assembly name or Id (repeatable)")
    ap.add_argument("--allowlist", metavar="FILE", help="text file, one allowed library name, assembly name or Id per line")
    rg = ap.add_argument_group("readiness (opt-in)")
    rg.add_argument("--yak", action="store_true",
                    help="look up each plug-in's published builds on the Yak package server (network)")
    rg.add_argument("--target-rhino", type=int, default=9, metavar="N", help="Rhino major to report on (default 9)")
    rg.add_argument("--platform", choices=("win", "mac"), help="also say whether this platform has an rhN build")
    rg.add_argument("--yak-prerelease", action="store_true", help="count pre-release versions as builds")
    rg.add_argument("--yak-cache", metavar="DIR", help="store Yak responses here and reuse them")
    rg.add_argument("--yak-max-age", type=float, default=24, metavar="HOURS", help="cache lifetime (default 24; not applied with --yak-offline)")
    rg.add_argument("--yak-offline", action="store_true", help="read the cache only; misses are lookup_failed")
    rg.add_argument("--yak-source", metavar="URL", help=f"Yak server (default {DEFAULT_SOURCE})")
    rg.add_argument("--installed", metavar="FILE",
                    help="installed plug-ins, one name, assembly name or Id per line (offline pre-open check)")
    rg.add_argument("--fail-on", action="append", metavar="COND",
                    help="exit 1 on: not-allowed, missing, not-found, no-rhN-build (repeatable)")
    ap.add_argument("--version", action="version", version=f"{TOOL_NAME} {__version__}")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        fail_on = _check_args(args)
        allow = _load_allow(args)
        installed = _load_list(args.installed, "Installed list") if args.installed else None  # before any lookup
    except GhxError as exc:
        sys.stderr.write(f"{sanitize(exc)}\n")
        return 2
    ghx, gh = discover(args.paths)
    if not ghx and not gh:
        sys.stderr.write("No .ghx files found. Check the path.\n")
        return 2
    results, errors = [], []
    for f in ghx + gh:
        try:
            results.append(read_manifest(f, clusters=not args.no_clusters))
        except GhxError as exc:
            errors.append((str(f), str(exc), exc.detail))
    rd = _readiness(results, args, installed) if (args.yak or args.installed) else None
    text = _json(results, errors, allow, rd) if args.format == "json" else _md(results, errors, allow, rd)
    if args.output:
        Path(args.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    for path, _msg, detail in errors:   # a cut Plugins.txt list is in the report; say so on stderr too
        g = (detail or {}).get("ghz") or {}
        if g.get("plugins_txt_entries_truncated"):
            sys.stderr.write(f"{TOOL_NAME}: warning: '{sanitize(path)}': only the first "
                             f"{len(g['plugins_txt_entries'])} of {g['plugins_txt_entries_total']} Plugins.txt "
                             "rows are listed.\n")
    if errors:
        return 2
    return _exit_for(results, allow, rd, fail_on)


def entry() -> None:  # pragma: no cover
    sys.exit(main())
