"""Read the package references written in a script's source, without running it.

Rhino 8/9 Script components install the packages their source names when the script
builds. The reference forms are documented by McNeel in "Script Package References"
(developer.rhino3d.com/guides/scripting/advanced-packages/): the short form ``#r: numpy``
or ``#requirements: a, b``, the full form ``#r "provider: spec"`` (pip, nuget, yak,
wheel), assembly files ``#r "X.dll"``, ``#wheel: path`` and PEP 723 ``# /// script``
blocks. ``# env:`` and ``# venv:`` name the environment the packages go into.

This is a line-based reader with linear-time patterns only. Every line that starts like a
reference is reported: what is not understood is kept verbatim as ``unrecognised``, so a
reference is over-reported rather than missed. Where exactly Rhino accepts these lines
(only in a header, or anywhere) is not established; every line is read.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

MAX_LINE = 4096
_SHORT = re.compile(r"^[ \t]*(?:#|//)[ \t]*(r|requirements|wheel|env|venv)(?![A-Za-z0-9_])[ \t]*:(.*)$")
_FULL = re.compile(r'^[ \t]*(?:#|//)[ \t]*r(?![A-Za-z0-9_])[ \t]*"([^"]*)"?[ \t]*(.*)$')
_LOOKS = re.compile(r"^[ \t]*(?:#|//)[ \t]*(?:r|requirements|wheel)(?![A-Za-z0-9_])")
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[A-Za-z0-9._,-]*\])?(?:[<>=!~][^ \t]*)?$")
_OPS = re.compile(r"[ \t]*([<>=!~,]+)[ \t]*")
_PEP723_OPEN = re.compile(r"^[ \t]*#[ \t]*///[ \t]*script[ \t]*$")
_PEP723_CLOSE = re.compile(r"^[ \t]*#[ \t]*///[ \t]*$")
_QUOTED = re.compile(r'"([^"\\]*)"|\'([^\'\\]*)\'')
PROVIDERS = ("pip", "nuget", "yak", "wheel")
_INDEX_OPTS = ("--index-url", "-i", "--extra-index-url", "--find-links", "-f")


@dataclass
class Directive:
    provider: str            # pip | nuget | yak | wheel | assembly | env | venv | unrecognised
    spec: str
    line: int                # 1-based line number in the source
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"provider": self.provider, "spec": self.spec, "line": self.line, "flags": list(self.flags)}


def _is_path(text: str) -> bool:
    return bool(re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|/|~|\.{1,2}[\\/])", text)) or "/" in text or "\\" in text


def _split_short(rest: str) -> list[str]:
    """``a, b>=1,<2`` -> ``["a", "b>=1,<2"]``: a comma starts a new package only before a name."""
    parts, cur = [], ""
    for piece in rest.split(","):
        if cur and re.match(r"^[ \t]*[A-Za-z0-9]", piece):
            parts.append(cur.strip())
            cur = piece
        else:
            cur = f"{cur},{piece}" if cur else piece
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _pip(spec: str, line: int) -> Directive:
    flags = []
    tokens = spec.split()
    low = [t.lower() for t in tokens]
    if any(t.startswith("git+") for t in low):
        flags.append("git_url")
    for i, t in enumerate(low):
        if t in _INDEX_OPTS or any(t.startswith(o + "=") for o in _INDEX_OPTS if o.startswith("--")):
            value = tokens[i + 1] if "=" not in t and i + 1 < len(tokens) else t.partition("=")[2]
            if re.match(r"^[a-z][a-z0-9+.-]*://", value.lower()):
                flags.append("custom_index")
            elif value:
                flags.append("local_path")
        if t == "--no-index":
            flags.append("no_index")
        if t in ("--editable", "-e") or t.startswith("--editable="):
            flags += ["editable", "local_path"]
    packages, skip = [], False
    for t in tokens:
        if skip:
            skip = False
        elif t.startswith("-"):
            skip = t.lower() in _INDEX_OPTS + ("--editable", "-e")
        else:
            packages.append(t)
    if any(_is_path(t) and not t.lower().startswith("git+") for t in packages) and "local_path" not in flags:
        flags.append("local_path")
    pinned = [t for t in packages if "==" in t or (t.lower().startswith("git+") and "@" in t.split("://", 1)[-1])]
    if not packages or len(pinned) < len(packages):
        flags.append("unpinned")
    return Directive("pip", spec, line, sorted(set(flags)))


def _short_pip(token: str, line: int) -> Directive:
    if token.lower().startswith("git+"):
        return _pip(token, line)
    compact = _OPS.sub(r"\1", token)
    if _NAME.match(compact):
        return _pip(compact, line)
    return Directive("unrecognised", token, line)


def _full(body: str, line: int, raw: str) -> list[Directive]:
    provider, sep, spec = body.partition(":")
    provider, spec = provider.strip().lower(), spec.strip()
    if sep and provider in PROVIDERS:
        if provider == "pip":
            return [_pip(spec, line)]
        if provider == "wheel":
            return [Directive("wheel", spec, line, ["local_path"] if _is_path(spec) else [])]
        name, _, version = spec.partition(",")
        flags = [] if version.strip() else ["unpinned"]
        return [Directive(provider, spec, line, flags)]
    if not sep or re.match(r"^[A-Za-z]$", provider):       # "X.dll" or "C:\path\X.dll"
        if body.strip().lower().endswith((".dll", ".exe")) or _is_path(body.strip()):
            return [Directive("assembly", body.strip(), line, ["local_path"] if _is_path(body.strip()) else [])]
    return [Directive("unrecognised", raw.strip(), line)]


def parse_directives(text: str) -> list[Directive]:
    """Package references in ``text`` (Python or C# source), in source order."""
    out: list[Directive] = []
    in_block, block, long_in_block = False, [], []
    if text.startswith("\ufeff"):          # a leading BOM must not hide a reference on line 1
        text = text[1:]
    for n, raw in enumerate(text.splitlines(), 1):
        if len(raw) > MAX_LINE:
            if in_block:   # reported, never dropped: it may be one of the block's dependencies
                long_in_block.append((n, raw[:200]))
            elif _LOOKS.match(raw[:64]):
                out.append(Directive("unrecognised", raw[:200], n, ["line_too_long"]))
            continue
        if in_block:
            if _PEP723_CLOSE.match(raw):
                out += _block(block, long_in_block)
                in_block, block, long_in_block = False, [], []
            else:
                block.append((n, re.sub(r"^[ \t]*#[ \t]?", "", raw)))
            continue
        if _PEP723_OPEN.match(raw):
            in_block = True
            continue
        m = _FULL.match(raw)
        if m:
            out += _full(m.group(1), n, raw)
            continue
        m = _SHORT.match(raw)
        if m:
            key, rest = m.group(1), m.group(2).strip()
            if key in ("env", "venv"):
                out.append(Directive(key, rest, n))
            elif key == "wheel":
                out.append(Directive("wheel", rest, n, ["local_path"] if _is_path(rest) else []))
            else:
                out += [_short_pip(tok, n) for tok in _split_short(rest)] or [Directive("unrecognised", raw.strip(), n)]
            continue
    if in_block:   # unterminated block: still report what it asks for
        out += _block(block, long_in_block, ["unterminated_block"])
    return out


def _block(block, long_lines, extra=()) -> list[Directive]:
    """A PEP 723 block's dependencies plus its over-long lines (``line_too_long``), in source order."""
    found = _pep723(block, extra)
    found += [Directive("unrecognised", text, n, sorted({"line_too_long", "pep723", *extra})) for n, text in long_lines]
    return sorted(found, key=lambda d: d.line)


def _pep723(block: list[tuple[int, str]], extra=()) -> list[Directive]:
    """``dependencies = [...]`` of a PEP 723 block (may span lines); other fields are ignored."""
    out, collecting = [], False
    for n, content in block:
        if not collecting:
            m = re.match(r"^[ \t]*dependencies[ \t]*=[ \t]*\[(.*)$", content)
            if not m:
                continue
            collecting, content = True, m.group(1)
        unquoted = _QUOTED.sub(lambda m: " " * len(m.group(0)), content)   # ']' inside "a[b]" is not the end
        cut = unquoted.find("]")
        body, closed = (content[:cut], True) if cut >= 0 else (content, False)
        for q in _QUOTED.finditer(body):
            d = _pip(q.group(1) if q.group(1) is not None else q.group(2), n)
            d.flags = sorted(set(d.flags) | {"pep723", *extra})
            out.append(d)
        if closed:
            collecting = False
    return out
