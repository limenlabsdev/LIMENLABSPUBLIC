"""Text and Markdown rendering of a 3dm-size scan."""
from __future__ import annotations

import unicodedata

NOTE = (
    "All sizes are bytes as stored in the file, chunk headers included; data inside a chunk may be "
    "compressed. This report says where bytes are, not why they are there."
)


def clean(text) -> str:
    """Make a string safe to print: control and format characters become '?'."""
    return "".join(
        "?" if unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp") else ch for ch in str(text)
    )


def _n(value: int) -> str:
    return f"{value:,}"


def _fmt_version(d: dict) -> str:
    fmt = d["rhino_format"]
    return f"archive version {d['archive_version']}" + (f" ({fmt} format)" if fmt else "")


def _id_label(row: dict, key: str) -> str:
    ident = row[key] or "unknown id"
    return f"{ident} ({row['name']})" if row["name"] else ident


def _rows(d: dict, top_children: int = 6):
    """Yield (indent, label, bytes, percent, records) for the sections table."""
    total = d["file_bytes"] or 1
    for s in d["sections"]:
        yield 0, s["name"], s["bytes"], s["percent"], s.get("records")
        for c in s.get("children", [])[:top_children]:
            if len(s["children"]) > 1 or c["name"] != s["name"]:
                yield 1, c["name"], c["bytes"], round(100.0 * c["bytes"] / total, 2), c["records"]


def render_text(d: dict) -> str:
    out = [f"3dm-size: {clean(d['file'])}", ""]
    out.append(f"File: {_n(d['file_bytes'])} bytes, {_fmt_version(d)}")
    out.append(NOTE)
    out += ["", "Where the bytes are", f"  {'Section':<34}{'Bytes':>14}{'% of file':>11}{'Records':>10}"]
    for indent, label, nbytes, pct, rec in _rows(d):
        text = ("  " if indent else "") + label
        out.append(f"  {text:<34}{_n(nbytes):>14}{pct:>11.2f}{'' if rec is None else _n(rec):>10}")
    o = d["objects"]
    out += ["", f"Objects: {_n(o['count'])} in the object table, {_n(o['record_bytes'])} bytes"]
    if o["count"]:
        out.append(f"  {'Type':<24}{'Count':>10}{'Bytes':>16}{'Largest':>14}")
        for t in o["by_type"]:
            out.append(f"  {t['type']:<24}{_n(t['count']):>10}{_n(t['bytes']):>16}{_n(t['largest']):>14}")
        out += ["", "  Where the object bytes are"]
        for k, v in o["parts"].items():
            out.append(f"    {k.replace('_', ' '):<26}{_n(v):>16}")
    if o["top"]:
        out += ["", f"Largest objects (top {len(o['top'])})", f"  {'Bytes':>14}  {'Type':<20}{'Layer':>6}  Id"]
        for e in o["top"]:
            layer = "?" if e["layer_index"] is None else str(e["layer_index"])
            out.append(f"  {_n(e['bytes']):>14}  {e['type']:<20}{layer:>6}  {e['id'] or 'unknown'}")
    u = d["user_data"]
    if u["plugin_records"]:
        out += ["", "Plug-in data in the user table (by plug-in id)"]
        for r in u["plugin_records"][:20]:
            out.append(f"  {_n(r['bytes']):>14}  {_n(r['records']):>6} record(s)  {_id_label(r, 'id')}")
    if u["object_user_data"]:
        out += ["", "User data attached to objects (by application id)"]
        for r in u["object_user_data"][:20]:
            out.append(f"  {_n(r['bytes']):>14}  {_n(r['chunks']):>6} chunk(s)   {_id_label(r, 'application_id')}")
    if d["errors"]:
        out += ["", "Problems reading the file"] + [f"  - {clean(e)}" for e in d["errors"]]
    if d["notes"]:
        out += ["", "Notes"] + [f"  - {clean(n)}" for n in d["notes"]]
    return "\n".join(out) + "\n"


def _md(text) -> str:
    return clean(text).replace("|", "\\|").replace("`", "'")


def render_markdown(d: dict) -> str:
    out = [f"# 3dm-size: {_md(d['file'])}", ""]
    out.append(f"{_n(d['file_bytes'])} bytes, {_fmt_version(d)}.")
    out += ["", NOTE, "", "## Where the bytes are", "", "| Section | Bytes | % of file | Records |", "|---|---:|---:|---:|"]
    for indent, label, nbytes, pct, rec in _rows(d):
        name = ("&nbsp;&nbsp;" if indent else "") + _md(label)
        out.append(f"| {name} | {_n(nbytes)} | {pct:.2f} | {'' if rec is None else _n(rec)} |")
    o = d["objects"]
    out += ["", "## Objects", "", f"{_n(o['count'])} objects, {_n(o['record_bytes'])} bytes."]
    if o["count"]:
        out += ["", "| Type | Count | Bytes | Largest |", "|---|---:|---:|---:|"]
        out += [f"| {_md(t['type'])} | {_n(t['count'])} | {_n(t['bytes'])} | {_n(t['largest'])} |" for t in o["by_type"]]
        out += ["", "| Part | Bytes |", "|---|---:|"]
        out += [f"| {k.replace('_', ' ')} | {_n(v)} |" for k, v in o["parts"].items()]
    if o["top"]:
        out += ["", f"## Largest objects (top {len(o['top'])})", "", "| Bytes | Type | Layer index | Id |", "|---:|---|---:|---|"]
        for e in o["top"]:
            layer = "" if e["layer_index"] is None else str(e["layer_index"])
            out.append(f"| {_n(e['bytes'])} | {_md(e['type'])} | {layer} | {e['id'] or 'unknown'} |")
    u = d["user_data"]
    if u["plugin_records"]:
        out += ["", "## Plug-in data in the user table", "", "| Bytes | Records | Plug-in id |", "|---:|---:|---|"]
        out += [f"| {_n(r['bytes'])} | {_n(r['records'])} | {_md(_id_label(r, 'id'))} |" for r in u["plugin_records"][:20]]
    if u["object_user_data"]:
        out += ["", "## User data attached to objects", "", "| Bytes | Chunks | Application id |", "|---:|---:|---|"]
        out += [f"| {_n(r['bytes'])} | {_n(r['chunks'])} | {_md(_id_label(r, 'application_id'))} |" for r in u["object_user_data"][:20]]
    if d["errors"]:
        out += ["", "## Problems reading the file", ""] + [f"- {_md(e)}" for e in d["errors"]]
    if d["notes"]:
        out += ["", "## Notes", ""] + [f"- {_md(n)}" for n in d["notes"]]
    return "\n".join(out) + "\n"
