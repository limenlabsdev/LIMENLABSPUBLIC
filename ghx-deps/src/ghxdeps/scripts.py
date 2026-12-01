"""ghx-scripts: list the code a Grasshopper definition would run, and the packages it asks for,
before opening it.

Reads a .ghx or binary .gh (clusters included, at any depth) without Rhino and without running
anything. Code components are found by component type GUID, never by name, so a script component
saved under another name (for example as a plug-in user object) is still listed. For each one the
report gives the saved name, where it is, the size and SHA-256 of its source, and the package
references in the source (see ``directives``). Timers (Trigger), Hops and Expression components
are listed too.

This is an inventory, not a verdict: it does not say whether code is harmful, and an empty
report does not mean a file is harmless (see the README).
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from .directives import Directive, parse_directives
from .manifest import GhxError, discover, load_definition

SCHEMA = "ghx-scripts/1"
MIB = 1024 * 1024
TOOL = "ghx-scripts"

# Type GUIDs, each seen in a public file (see the ghx-deps docs). kind -> (language, how the source is stored)
CODE_TYPES = {
    "719467e6-7cf5-4848-99b0-c5dd57e5442c": ("python3-r8", "python", "r8"),
    "97aa26ef-88ae-4ba6-98a6-ed6ddeca11d1": ("ironpython2-r8", "python", "r8"),
    "b6ba1144-02d6-4a2d-b53c-ec62e290eeb7": ("csharp-r8", "csharp", "r8"),
    "410755b1-224a-4c1e-a407-bf32fb45ea7e": ("ghpython", "python", "ghpython"),
    "a9a8ebd2-fff5-4c44-a8f5-739736d129ba": ("csharp-legacy", "csharp", "legacy"),
}
TRIGGER = "5a2b0735-ba98-4b7d-a7d3-c1dfc04475ad"
HOPS = "c69bb52c-88ba-4640-b69f-188d111029e8"
EXPRESSION = "9df5e896-552d-4c8c-b9ca-4fc147ffa022"
CLUSTER = "f31d8d7a-7536-4cf2-9679-6a5f8a1b3b4d"
EXTENSIONS = {"python": "py", "csharp": "cs", "unknown": "txt"}
FAIL_ON = ("code", "packages", "git", "custom-index", "local-path", "timer", "hops", "any")

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CONTROL_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_HEX = re.compile(r"[^0-9a-f]")


def sanitize(text: str | None, *, multiline: bool = False) -> str:
    """``text`` with ANSI escapes, control characters and bidi overrides replaced by ``?``.

    ``multiline`` keeps newlines and tabs (for source text); otherwise they are replaced too.
    """
    if not text:
        return ""
    text = _ANSI.sub("?", text)
    return (_CONTROL if multiline else _CONTROL_LINE).sub("?", text)


@dataclass(frozen=True)
class ScriptLimits:
    max_source_bytes: int = 4 * MIB      # decoded source of one component
    max_total_source_bytes: int = 64 * MIB   # all components of one file


@dataclass
class CodeComponent:
    kind: str
    type_guid: str
    name: str
    nickname: str
    instance_guid: str
    cluster_path: list[str]
    source: str                 # decoded source (or the linked path when not embedded)
    embedded: bool
    heuristic: bool = False     # found by item shape, not by a known type GUID
    decode_errors: int = 0
    directives: list[Directive] = field(default_factory=list)
    locked: bool | None = None  # saved Container item "Locked" (disabled); None when absent or not true/false
    hidden: bool | None = None  # saved Container item "Hidden" (preview off); None when absent or not true/false

    @property
    def state_label(self) -> str:
        """Short text for the saved state, empty when nothing was saved."""
        parts = []
        if self.locked is not None:
            parts.append("locked (disabled)" if self.locked else "not locked")
        if self.hidden is not None:
            parts.append("preview off" if self.hidden else "preview on")
        return ", ".join(parts)

    @property
    def language(self) -> str:
        return next((lang for k, lang, _ in CODE_TYPES.values() if k == self.kind), "unknown")

    def to_dict(self, show_code: bool = False) -> dict:
        raw = self.source.encode("utf-8", "surrogatepass")
        d = {"kind": self.kind, "type_guid": self.type_guid, "name": sanitize(self.name),
             "nickname": sanitize(self.nickname), "instance_guid": sanitize(self.instance_guid),
             "cluster_path": [sanitize(c) for c in self.cluster_path], "embedded": self.embedded,
             "lines": len(self.source.splitlines()) if self.embedded else 0,
             "bytes": len(raw) if self.embedded else 0,
             "sha256": hashlib.sha256(raw).hexdigest() if self.embedded else None,
             "directives": [{**x.to_dict(), "spec": sanitize(x.spec)} for x in self.directives],
             "locked": "not read" if self.locked is None else self.locked,
             "hidden": "not read" if self.hidden is None else self.hidden}
        if not self.embedded:
            d["linked_path"] = sanitize(self.source)
        if self.heuristic:
            d["heuristic"] = True
        if self.decode_errors:
            d["decode_errors"] = self.decode_errors
        if show_code and self.embedded:
            d["source"] = sanitize(self.source, multiline=True)
        return d


@dataclass
class ScriptReport:
    path: str
    source_format: str
    warnings: list[str] = field(default_factory=list)
    code: list[CodeComponent] = field(default_factory=list)
    triggers: list[dict] = field(default_factory=list)
    hops: list[dict] = field(default_factory=list)
    expressions: list[dict] = field(default_factory=list)
    clusters: int = 0
    max_depth: int = 0

    def summary(self) -> dict:
        ds = [d for c in self.code for d in c.directives]
        packages = [d for d in ds if d.provider not in ("env", "venv")]
        return {"code": len(self.code), "packages": len(packages),
                "git": sum("git_url" in d.flags for d in ds),
                "custom_index": sum("custom_index" in d.flags for d in ds),
                "local_path": sum("local_path" in d.flags for d in ds),
                "timer": len(self.triggers), "hops": len(self.hops), "expressions": len(self.expressions)}

    def to_dict(self, show_code: bool = False) -> dict:
        return {"file": sanitize(self.path), "source_format": self.source_format,
                "warnings": [sanitize(w) for w in self.warnings],
                "code_components": [c.to_dict(show_code) for c in self.code],
                "triggers": self.triggers, "hops": self.hops, "expressions": self.expressions,
                "clusters": {"count": self.clusters, "max_depth": self.max_depth, "not_inspected": 0},
                "enabled_state": "per component",
                "summary": self.summary()}


def _item(chunk: ET.Element | None, name: str) -> ET.Element | None:
    return None if chunk is None else chunk.find(f"items/item[@name='{name}']")


def _val(chunk: ET.Element | None, name: str) -> str:
    el = _item(chunk, name)
    return (el.text or "") if el is not None else ""


class _Budget:
    def __init__(self, limits: ScriptLimits):
        self.limits, self.total = limits, 0

    def take(self, n: int, where: str) -> None:
        if n > self.limits.max_source_bytes:
            raise GhxError(f"{where} has more than {self.limits.max_source_bytes} bytes of source, the limit")
        self.total += n
        if self.total > self.limits.max_total_source_bytes:
            raise GhxError(f"the file has more than {self.limits.max_total_source_bytes} bytes of script "
                           "source in total, the limit")


def _r8_source(container: ET.Element, budget: _Budget, where: str) -> tuple[str, int]:
    el = _item(container.find("chunks/chunk[@name='Script']"), "Text")
    text = "".join((el.text or "").split()) if el is not None else ""
    budget.take(len(text) * 3 // 4, where)          # checked before decoding
    if len(text) % 4:                               # same answer on every Python (3.12+ rejects excess '=')
        raise GhxError(f"{where}: its Script text is not valid base64")
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        raise GhxError(f"{where}: its Script text is not valid base64") from None
    try:
        return raw.decode("utf-8"), 0
    except UnicodeDecodeError:
        decoded = raw.decode("utf-8", errors="replace")
        return decoded, max(1, decoded.count("\ufffd"))


def _state(container: ET.Element, name: str) -> bool | None:
    """A saved boolean item of the component itself (not of its parameters); None if absent or unclear."""
    text = _val(container, name).strip().lower() if _item(container, name) is not None else ""
    return {"true": True, "false": False}.get(text)


def _plain_source(container: ET.Element, names: tuple[str, ...], budget: _Budget, where: str) -> str:
    parts = [_val(container, n) for n in names if _item(container, n) is not None]
    text = "\n".join(p for p in parts if p)
    budget.take(len(text.encode("utf-8", "surrogatepass")), where)
    return text


def _code_from(obj: ET.Element, container: ET.Element, path: list[str], budget: _Budget,
               where: str) -> CodeComponent | None:
    guid = _val(obj, "GUID").strip().lower()
    known = CODE_TYPES.get(guid)
    if known:
        kind, _lang, store = known
        heuristic = False
    elif container.find("chunks/chunk[@name='Script']/items/item[@name='Text']") is not None:
        kind, store, heuristic = "unknown-code", "r8", True
    elif _item(container, "CodeInput") is not None:
        kind, store, heuristic = "unknown-code", "ghpython", True
    elif _item(container, "ScriptSource") is not None:
        kind, store, heuristic = "unknown-code", "legacy", True
    else:
        return None
    errors, embedded = 0, True
    if store == "r8":
        source, errors = _r8_source(container, budget, where)
    elif store == "ghpython":
        source = _plain_source(container, ("CodeInput",), budget, where)
        embedded = _val(container, "InputIsPath").strip().lower() != "true"
    else:
        source = _plain_source(container, ("ScriptSource", "AdditionalSource"), budget, where)
    c = CodeComponent(kind, guid, _val(container, "Name") or _val(obj, "Name"), _val(container, "NickName"),
                      _val(container, "InstanceGuid"), list(path), source, embedded, heuristic, errors,
                      locked=_state(container, "Locked"), hidden=_state(container, "Hidden"))
    if embedded:
        c.directives = parse_directives(source)
    return c


def _walk(definition: ET.Element, report: ScriptReport, limits: ScriptLimits) -> None:
    budget = _Budget(limits)
    stack = [(definition, [], 0)]
    while stack:
        doc, path, depth = stack.pop(0)
        report.max_depth = max(report.max_depth, depth)
        objects = doc.findall("chunks/chunk[@name='DefinitionObjects']/chunks/chunk[@name='Object']")
        for obj in objects:
            container = obj.find("chunks/chunk[@name='Container']")
            if container is None:
                continue
            guid = _val(obj, "GUID").strip().lower()
            label = sanitize(_val(container, "NickName") or _val(container, "Name") or "object")
            where = f"'{label}' ({_val(container, 'InstanceGuid')[:8] or 'no id'})"
            code = _code_from(obj, container, path, budget, where)
            if code is not None:
                report.code.append(code)
            base = {"name": sanitize(_val(container, "Name")), "nickname": sanitize(_val(container, "NickName")),
                    "instance_guid": sanitize(_val(container, "InstanceGuid")), "cluster_path": list(path)}
            if guid == TRIGGER:
                interval = _val(container, "Interval") or _val(container, "TimerInterval")
                report.triggers.append({**base, "interval_ms": int(interval) if _INTERVAL.fullmatch(interval.strip()) else None,
                                        "targets": len(container.findall("items/item[@name='Target']"))})
            elif guid == HOPS:
                loc = _val(container, "RemoteDefinitionLocation").strip()
                report.hops.append({**base, "location": sanitize(loc),
                                    "location_kind": "url" if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*://", loc)
                                    else ("path" if loc else "none"),
                                    "synchronous": _val(container, "SynchronousSolve").strip().lower() == "true"})
            elif guid == EXPRESSION:
                report.expressions.append({**base, "expression": sanitize(_val(container, "Expression"))[:500]})
            for holder in container.findall("items/item/cluster"):
                report.clusters += 1
                stack.append((holder[0], path + [label], depth + 1))


def read_scripts(path: str | Path, *, limits: ScriptLimits = ScriptLimits()) -> ScriptReport:
    """Inventory of one .ghx or .gh, clusters included. Raises GhxError when any part can't be read."""
    _root, definition, fmt, warnings = load_definition(path, allow_gh=True, clusters=True)
    report = ScriptReport(str(path), fmt, list(warnings))
    _walk(definition, report, limits)
    return report


def _hit(report: ScriptReport, cond: str) -> bool:
    s = report.summary()
    key = {"code": "code", "packages": "packages", "git": "git", "custom-index": "custom_index",
           "local-path": "local_path", "timer": "timer", "hops": "hops"}.get(cond)
    if key:
        return s[key] > 0
    return any(s[k] for k in ("code", "packages", "timer", "hops"))        # "any"


def _text(reports, errors, show_code: bool) -> str:
    out = []
    for r in reports:
        s = r.summary()
        out.append(f"{sanitize(r.path)} ({r.source_format}): {s['code']} code component(s), {s['packages']} package "
                   f"reference(s), {s['timer']} timer(s), {s['hops']} Hops, {s['expressions']} expression(s), "
                   f"{r.clusters} cluster(s) opened")
        for w in r.warnings:
            out.append(f"  warning: {sanitize(w)}")
        for c in r.code:
            d = c.to_dict(show_code)
            where = " in cluster " + " > ".join(d["cluster_path"]) if d["cluster_path"] else ""
            shown = f' shown as "{d["nickname"]}"' if d["nickname"] and d["nickname"] != d["name"] else ""
            size = f"{d['lines']} lines, {d['bytes']} bytes, sha256 {d['sha256'][:16]}" if c.embedded \
                else f"linked file {d['linked_path']}"
            tag = " (found by item shape, type not known)" if c.heuristic else ""
            state = f"  [{c.state_label}]" if c.state_label else ""
            out.append(f"  CODE  {c.kind}{tag} \"{d['name']}\"{shown}{where}  {size}{state}")
            for x in d["directives"]:
                flags = f" [{', '.join(x['flags'])}]" if x["flags"] else ""
                out.append(f"        line {x['line']}: {x['provider']} {x['spec']}{flags}")
            if show_code and c.embedded:
                out += ["        | " + line for line in d["source"].splitlines()]
        for t in r.triggers:
            out.append(f"  TIMER Trigger \"{t['nickname']}\" every {t['interval_ms']} ms, {t['targets']} target(s)")
        for h in r.hops:
            out.append(f"  HOPS  \"{h['nickname']}\" {h['location_kind']}: {h['location']}")
        for e in r.expressions:
            out.append(f"  EXPR  \"{e['nickname']}\": {e['expression']}")
    for path, msg in errors:
        out.append(f"{sanitize(path)}: NOT READ - {sanitize(msg)}")
    out.append("This lists code and package references; it does not say whether they are harmful. "
               "Locked/Hidden state is shown only when saved in the file.")
    return "\n".join(out) + "\n"


def _md_cell(text: str) -> str:
    return sanitize(text).replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`")


def _md(reports, errors) -> str:
    out = ["# Script inventory (ghx-scripts)", "",
           "Lists code and package references found in each file. It does not say whether they are harmful.", ""]
    for r in reports:
        out += [f"## {_md_cell(r.path)}", "", "| Kind | Name | Cluster | Lines | State | Package references |",
                "|---|---|---|---|---|---|"]
        for c in r.code:
            d = c.to_dict()
            refs = "; ".join(f"{x['provider']} {x['spec']}" for x in d["directives"]) or "none"
            out.append(f"| {c.kind} | {_md_cell(d['name'] + (' / ' + d['nickname'] if d['nickname'] else ''))} | "
                       f"{_md_cell(' > '.join(d['cluster_path'])) or 'top level'} | {d['lines']} | "
                       f"{_md_cell(c.state_label) or 'not saved'} | {_md_cell(refs)} |")
        s = r.summary()
        out += ["", f"Timers: {s['timer']}. Hops: {s['hops']}. Expressions: {s['expressions']}. "
                    f"Clusters opened: {r.clusters}.", ""]
    for path, msg in errors:
        out += [f"## {_md_cell(path)}", "", f"Not read: {_md_cell(msg)}", ""]
    return "\n".join(out) + "\n"


def extract(reports, directory: str | Path) -> list[Path]:
    """Write each embedded source to ``directory`` under a generated name; never overwrites."""
    target = Path(directory)
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for fi, r in enumerate(reports, 1):
        for ci, c in enumerate(r.code, 1):
            if not c.embedded:
                continue
            ident = _HEX.sub("", c.instance_guid.lower())[:8] or "noid"
            name = f"{fi:03d}-{ci:04d}-{c.kind}-{ident}.{EXTENSIONS.get(c.language, 'txt')}"
            path = target / name
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogatepass", newline="") as fh:
                fh.write(c.source)
            written.append(path)
    return written


_INTERVAL = re.compile(r"[0-9]{1,10}")   # ASCII digits only: str.isdigit() accepts "²" and int() then fails

EPILOG = """\
exit codes:
  0  every file read; no --fail-on condition hit
  1  every file read; a --fail-on condition hit
  2  a file (or a cluster in it) could not be read, --extract fails, or bad arguments

This is an inventory of what a definition would run and what its scripts ask Rhino to
install. It does not decide whether code is harmful. A component's saved Locked
(disabled) and Hidden (preview off) flags are shown when the file has them; when it
does not, the state is "not read".
"""


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog=TOOL, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
                                 description="List the script components, package references, timers and Hops "
                                             "calls in a Grasshopper .ghx or .gh before opening it, without Rhino.")
    ap.add_argument("paths", nargs="+", metavar="PATH", help=".ghx or .gh file, or folder (searched recursively)")
    ap.add_argument("--format", choices=("text", "json", "md"), default="text")
    ap.add_argument("--show-code", action="store_true", help="include each script's source in the report (text and json; not in md)")
    ap.add_argument("--extract", metavar="DIR", help="write each script's source to DIR (generated names, no overwrite)")
    ap.add_argument("--fail-on", action="append", choices=FAIL_ON, default=[],
                    help="exit 1 when any file has this (repeatable)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    ghx, gh = discover(args.paths)
    if not ghx and not gh:
        sys.stderr.write(f"{TOOL}: no .ghx or .gh files found. Check the path.\n")
        return 2
    reports, errors = [], []
    for f in ghx + gh:
        try:
            reports.append(read_scripts(f))
        except GhxError as exc:
            errors.append((str(f), str(exc)))
    if args.format == "json":
        doc = {"schema": SCHEMA, "files": [r.to_dict(args.show_code) for r in reports],
               "errors": [{"file": sanitize(p), "error": sanitize(m)} for p, m in errors]}
        sys.stdout.write(json.dumps(doc, indent=2) + "\n")
    elif args.format == "md":
        sys.stdout.write(_md(reports, errors))
    else:
        sys.stdout.write(_text(reports, errors, args.show_code))
    if args.extract:
        try:
            written = extract(reports, args.extract)
        except OSError as exc:
            sys.stderr.write(f"{TOOL}: could not extract ({exc.strerror or exc}); nothing is overwritten.\n")
            return 2
        sys.stderr.write(f"{TOOL}: wrote {len(written)} source file(s) to {sanitize(str(args.extract))}\n")
    if errors:
        return 2
    return 1 if any(_hit(r, c) for r in reports for c in args.fail_on) else 0


def entry() -> None:  # pragma: no cover
    sys.exit(main())
