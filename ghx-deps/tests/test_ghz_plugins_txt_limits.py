"""Plugins.txt in a .ghz without Requirements.root: row cap, repeated rows, unreadable entry, and the
Markdown header when no file was read. All files are synthetic (tests/ghz_writer.py)."""

from __future__ import annotations

import json
import struct
import zipfile

import pytest

import ghz_writer as W
from ghxdeps import ghz
from ghxdeps.manifest import GhxError, read_manifest

ROW = '{:08X}-1111-2222-3333-444455556666 (1.0) "T{}"'
STD = 'STANDARD-390c-4df5-8778-eca7227dc7cb (2.0.0.0) "Grasshopper"'


def jrun(run, *args):
    code, out, err = run(*args, "--format", "json")
    return code, json.loads(out), err


def txt(lines):
    return "\n".join(lines).encode("utf-8")


def old_ghz(tmp_path, lines, name="old.ghz", **kw):
    return W.make_ghz(tmp_path / name, None, extra={"Plugins.txt": txt(lines)}, **kw)


# ---- row cap (10,000) is reported -------------------------------------------------------------

def test_scan_counts_rows_beyond_the_cap():
    lines = [ROW.format(n, n) for n in range(ghz.PLUGINS_TXT_ENTRIES + 5)] + ["not a row"]
    rows, total = ghz.scan_plugins_txt(lines)
    assert len(rows) == ghz.PLUGINS_TXT_ENTRIES and total == ghz.PLUGINS_TXT_ENTRIES + 5
    assert ghz.parse_plugins_txt(lines) == rows   # unchanged API: rows only


def test_cap_hit_is_flagged_in_json_markdown_and_stderr(tmp_path, run):
    cap = ghz.PLUGINS_TXT_ENTRIES
    p = old_ghz(tmp_path, [ROW.format(n, n) for n in range(cap + 1)])
    code, doc, err = jrun(run, p)
    (e,) = doc["errors"]
    g = e["ghz"]
    assert code == 2
    assert len(g["plugins_txt_entries"]) == cap and g["plugins_txt_entries_total"] == cap + 1
    assert g["plugins_txt_entries_truncated"] is True and g["plugins_txt_duplicate_rows"] == 0
    assert f"lists at least {cap} plug-in(s)" in e["message"]
    assert f"Only the first {cap} of its {cap + 1} matching rows were read" in e["message"]
    assert f"only the first {cap} of {cap + 1} Plugins.txt rows are listed" in err
    code, out, err = run(p)
    assert code == 2 and "at least 10000 plug-in(s)" in " ".join(out.split())
    assert "ghx-deps: warning:" in err and "only the first 10000 of 10001" in err


def test_at_the_cap_is_not_flagged(tmp_path, run):
    cap = ghz.PLUGINS_TXT_ENTRIES
    p = old_ghz(tmp_path, [ROW.format(n, n) for n in range(cap)])
    code, doc, err = jrun(run, p)
    g = doc["errors"][0]["ghz"]
    assert code == 2 and g["plugins_txt_entries_truncated"] is False and g["plugins_txt_entries_total"] == cap
    assert "at least" not in doc["errors"][0]["message"] and "warning" not in err


# ---- repeated rows -----------------------------------------------------------------------------

def test_duplicate_rows_named_once_kept_in_json(tmp_path, run):
    dup = '1A2B3C4D-0001-0002-0003-00000000000A (1) "Dup 1"'
    p = old_ghz(tmp_path, [dup, dup, dup.replace("1A2B3C4D", "1a2b3c4d"), STD])   # lower-case hex = same GUID
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2
    assert len(e["ghz"]["plugins_txt_entries"]) == 4           # raw rows, file order
    assert e["ghz"]["plugins_txt_duplicate_rows"] == 2
    assert e["ghz"]["plugins_txt_entries_truncated"] is False
    assert ("lists 2 plug-in(s) (4 rows, 2 of them repeat an earlier row), 1 third-party: Dup 1 1."
            in e["message"])
    assert "Dup 1, Dup 1" not in e["message"]


def test_same_id_other_version_or_name_is_not_a_duplicate():
    rows = ghz.parse_plugins_txt(['1A2B3C4D-0001-0002-0003-00000000000A (1) "A"',
                                  '1A2B3C4D-0001-0002-0003-00000000000A (2) "A"',
                                  '1A2B3C4D-0001-0002-0003-00000000000A (1) "B"'])
    assert len(ghz.distinct_plugins_txt_rows(rows)) == 3


def test_standard_and_zero_id_rows_are_the_same(tmp_path, run):
    p = old_ghz(tmp_path, [STD, '00000000-390c-4df5-8778-eca7227dc7cb (2.0.0.0) "Grasshopper"'])
    _, doc, _ = jrun(run, p)
    e = doc["errors"][0]
    assert e["ghz"]["plugins_txt_duplicate_rows"] == 1
    assert "lists 1 plug-in(s) (2 rows, 1 of them repeat an earlier row)" in e["message"]


def test_no_duplicates_message_unchanged(tmp_path, run):
    p = old_ghz(tmp_path, [STD, ROW.format(7, 7)])
    _, doc, _ = jrun(run, p)
    assert "lists 2 plug-in(s), 1 third-party: T7 1.0." in doc["errors"][0]["message"]


# ---- unreadable Plugins.txt names Plugins.txt, not Requirements.root -------------------------------

def _patch_central(p, name, fn):
    data = bytearray(p.read_bytes())
    start = 0
    while (pos := data.find(b"PK\x01\x02", start)) >= 0:
        n = struct.unpack_from("<H", data, pos + 28)[0]
        if data[pos + 46:pos + 46 + n] == name:
            fn(data, pos)
        start = pos + 4
    p.write_bytes(bytes(data))


def _check_plugins_txt_not_read(p, run, reason):
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2
    assert "Requirements.root could not be read" not in e["message"]
    assert "may be damaged or saved by a newer" not in e["message"]
    assert "no Requirements.root entry at the archive root" in e["message"]
    assert f"It has a Plugins.txt entry, but it was not read: {reason}" in e["message"]
    assert e["ghz"]["plugins_txt"] is None and e["ghz"]["plugins_txt_entries"] is None
    assert e["ghz"]["plugins_txt_error"].startswith(reason)
    assert e["container"]["entry_count"] == 4 and e["container"]["requirements_entry"] is None
    code, out, _ = run(p)
    assert code == 2 and "Plugins.txt entry, but it was not read" in " ".join(out.split())
    assert "GHALibraries" not in out


def test_plugins_txt_over_1_mib(tmp_path, run):
    row = b'1A2B3C4D-0001-0002-0003-00000000000A (1.0)  "Big"\n'
    p = W.make_ghz(tmp_path / "big.ghz", None, extra={"Plugins.txt": row * ((1 << 20) // len(row) + 50)})
    _check_plugins_txt_not_read(p, run, "the Plugins.txt entry is larger than 1 MiB")


def test_plugins_txt_encrypted(tmp_path, run):
    p = old_ghz(tmp_path, [STD], compression=zipfile.ZIP_STORED)
    _patch_central(p, b"Plugins.txt", lambda d, pos: d.__setitem__(pos + 8, d[pos + 8] | 1))
    _check_plugins_txt_not_read(p, run, "the Plugins.txt entry is encrypted")


def test_plugins_txt_over_ratio(tmp_path, run):
    p = old_ghz(tmp_path, [STD] * 200)
    _patch_central(p, b"Plugins.txt", lambda d, pos: struct.pack_into("<L", d, pos + 20, 1))
    _check_plugins_txt_not_read(p, run, "the Plugins.txt entry's compression ratio is over 1000:1")


def test_read_manifest_raises_with_plugins_txt_error(tmp_path):
    p = old_ghz(tmp_path, [STD], compression=zipfile.ZIP_STORED)
    _patch_central(p, b"Plugins.txt", lambda d, pos: d.__setitem__(pos + 8, d[pos + 8] | 1))
    with pytest.raises(GhxError) as ei:
        read_manifest(p)
    assert ei.value.detail["ghz"]["plugins_txt_error"] == "the Plugins.txt entry is encrypted"


# ---- Markdown header when nothing was read ---------------------------------------------------------

def test_header_when_every_ghz_is_not_read(tmp_path, run):
    a = old_ghz(tmp_path, [STD], name="a.ghz")
    b = W.make_ghz(tmp_path / "b.ghz", None)
    code, out, _ = run(a, b)
    head = out.split("\n\n")[1]
    assert code == 2 and "GHALibraries" not in out
    assert head.endswith("No file was read, so no plug-ins or libraries are listed; the reason for each file "
                         "is below.")


def test_header_when_a_ghx_is_not_read(tmp_path, run):
    g = tmp_path / "bad.ghx"
    g.write_text("<Archive", encoding="utf-8")
    code, out, _ = run(g)
    assert code == 2 and "GHALibraries" not in out and "No file was read" in out
