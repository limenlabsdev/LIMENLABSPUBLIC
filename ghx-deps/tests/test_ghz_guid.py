"""Grasshopper 2 ids as GUID strings, and Plugins.txt rows for a .ghz without Requirements.root.

All files are synthetic (tests/ghz_writer.py). The GUID pairs below were checked against public
sample files (each file's Requirements.root id bytes vs. the id its own Plugins.txt lists).
"""

from __future__ import annotations

import json
import uuid

import pytest

import ghz_writer as W
import make_fixtures as mf
from ghxdeps import diff, ghz
from ghxdeps.manifest import GhxError, read_manifest

# Plugins.txt id of a plug-in shipped with Grasshopper, and the same id as a GUID.
STD_TXT = "STANDARD-390c-4df5-8778-eca7227dc7cb"
STD_GUID = "00000000-390c-4df5-8778-eca7227dc7cb"


def jrun(run, *args):
    code, out, err = run(*args, "--format", "json")
    return code, json.loads(out), err


def plugins_txt(*rows, eol="\n", bom=False):
    text = eol.join(f'{i} ({v})                "{n}"' for i, v, n in rows)
    return (b"\xef\xbb\xbf" if bom else b"") + text.encode("utf-8")


# ---- GUID text ----------------------------------------------------------------------------------

def test_guid_text_uses_dotnet_byte_order():
    raw = uuid.UUID(STD_GUID).bytes_le
    assert ghz.guid_text(raw.hex()) == STD_GUID
    assert ghz.guid_text(raw.hex().upper()) == STD_GUID
    # First three groups are little-endian: bytes 00 01 02 03 | 04 05 | 06 07 | ...
    assert ghz.guid_text(bytes(range(16)).hex()) == "03020100-0504-0706-0809-0a0b0c0d0e0f"


@pytest.mark.parametrize("bad", ["", "00", "zz" * 16, "0" * 31, "0" * 33, "0" * 30 + "\n0"])
def test_guid_text_rejects_non_ids(bad):
    assert ghz.guid_text(bad) == ""


def test_json_keeps_gh2_id_and_adds_gh2_guid(tmp_path, run):
    p = W.sample(tmp_path / "s.ghz")
    code, doc, _ = jrun(run, p)
    assert code == 0
    libs = doc["files"][0]["libraries"]
    assert libs and all(len(l["gh2_id"]) == 32 for l in libs)
    for l in libs:
        assert l["gh2_guid"] == str(uuid.UUID(bytes_le=bytes.fromhex(l["gh2_id"])))
    ex = next(l for l in libs if l["name"] == "Example Plugin")
    assert ex["gh2_id"] == W.gid(500).hex() and ex["gh2_guid"] == "00000000-01f4-0000-0000-000000000000"


def test_ghx_rows_have_no_gh2_keys(tmp_path, run):
    p = tmp_path / "a.ghx"
    p.write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    code, doc, _ = jrun(run, p)
    assert code == 0
    assert all("gh2_guid" not in l and "gh2_id" not in l for l in doc["files"][0]["libraries"])


def test_markdown_shows_guid_not_hex(tmp_path, run):
    p = W.sample(tmp_path / "s.ghz")
    code, out, _ = run(p)
    assert code == 0
    assert "| GH2 id (GUID) |" in out
    assert "| 00000000-01f4-0000-0000-000000000000 |" in out
    assert W.gid(500).hex() not in out


def test_readiness_record_has_gh2_guid(tmp_path, run):
    p = W.sample(tmp_path / "s.ghz")
    inst = tmp_path / "installed.txt"
    inst.write_text("", encoding="utf-8")
    code, doc, _ = jrun(run, p, "--installed", inst)
    recs = doc["readiness"]["libraries"]
    ex = next(r for r in recs if r["name"] == "Example Plugin")
    assert ex["gh2_guid"] == "00000000-01f4-0000-0000-000000000000" and ex["gh2_id"] == W.gid(500).hex()


def test_diff_json_has_gh2_guid_and_text_unchanged(tmp_path, capsys):
    a = W.sample(tmp_path / "a.ghz")
    b = W.sample(tmp_path / "b.ghz", third_party=(("Example Plugin", (1, 3, 0, 0)),))
    assert diff.main([str(a), str(b), "--json"]) == 0
    (c,) = json.loads(capsys.readouterr().out)
    assert c["gh2_id"] == W.gid(500).hex() and c["gh2_guid"] == "00000000-01f4-0000-0000-000000000000"
    diff.main([str(a), str(b)])
    assert f'plugin gh2_id="{W.gid(500).hex()}"' in capsys.readouterr().out


# ---- Markdown header line -------------------------------------------------------------------------

def test_header_line_for_ghz_only(tmp_path, run):
    _, out, _ = run(W.sample(tmp_path / "s.ghz"))
    assert "Requirements.root entry; the document itself is not read." in out
    assert "GHALibraries" not in out.split("\n\n")[1]


def test_header_line_for_mixed_and_ghx_only(tmp_path, run):
    g = tmp_path / "a.ghx"
    g.write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    _, mixed, _ = run(g, W.sample(tmp_path / "s.ghz"))
    assert "GHALibraries list and, for Grasshopper 2 .ghz files, the plug-ins in Requirements.root" in mixed
    _, only, _ = run(g)
    assert ("Libraries are those the definition records in its GHALibraries list; components are counted "
            "by name.") in only


# ---- Plugins.txt ----------------------------------------------------------------------------------

def test_parse_plugins_txt_rows():
    lines = [f'{STD_TXT} (2.0.0.0)                "Grasshopper"',
             '1A2B3C4D-1111-2222-3333-444455556666 (1.4.2.0) "Some Tool"',
             "not a row", "", 'STANDARD-xxxx-4df5-8778-eca7227dc7cb (2.0.0.0) "Bad id"',
             f'{STD_TXT} 2.0.0.0 "No brackets"']
    rows = ghz.parse_plugins_txt(lines)
    assert rows == [
        {"id": STD_TXT, "guid": STD_GUID, "standard": True, "version": "2.0.0.0", "name": "Grasshopper"},
        {"id": "1A2B3C4D-1111-2222-3333-444455556666", "guid": "1a2b3c4d-1111-2222-3333-444455556666",
         "standard": False, "version": "1.4.2.0", "name": "Some Tool"}]


def test_parse_plugins_txt_cleans_text():
    (row,) = ghz.parse_plugins_txt([f'{STD_TXT} (2.0\x1b[31m) "Na\u202eme\x07"'])
    assert row["name"] == "Na?me?" and "\x1b" not in row["version"]


def test_core_only_plugins_txt_message_and_json(tmp_path, run):
    txt = plugins_txt((STD_TXT, "2.0.0.0", "Grasshopper"),
                      ("STANDARD-745e-4e2f-ac1b-8aa179bb0973", "2.0.0.0", "Mathematics"), eol="\r\n", bom=True)
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": txt})
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2
    ents = e["ghz"]["plugins_txt_entries"]
    assert [x["guid"] for x in ents] == [STD_GUID, "00000000-745e-4e2f-ac1b-8aa179bb0973"]
    assert all(x["standard"] for x in ents)
    assert ("lists 2 plug-in(s), all marked STANDARD (shipped with Grasshopper): Grasshopper 2.0.0.0, "
            "Mathematics 2.0.0.0.") in e["message"]
    assert "not checked as requirements" in e["message"]
    assert len(e["ghz"]["plugins_txt"]) == 2   # raw lines kept as before


def test_third_party_plugins_txt_named_first(tmp_path, run):
    rows = [(STD_TXT, "2.0.0.0", "Grasshopper")] + [
        (f"{n:08X}-1111-2222-3333-444455556666", f"1.{n}.0.0", f"Tool {n:02d}") for n in range(1, 13)]
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": plugins_txt(*rows)})
    code, out, _ = run(p)
    assert code == 2
    msg = " ".join(out.split())
    assert "lists 13 plug-in(s), 12 third-party: Tool 01 1.1.0.0," in msg
    assert "Tool 10 1.10.0.0 and 2 more." in msg and "Tool 11" not in msg and "Grasshopper 2.0.0.0" not in msg


def test_plugins_txt_entries_beyond_the_50_raw_lines(tmp_path, run):
    rows = [(f"{n:08x}-1111-2222-3333-444455556666", "1.0.0.0", f"T{n}") for n in range(1, 61)]
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": plugins_txt(*rows)})
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2 and len(e["ghz"]["plugins_txt"]) == 50 and len(e["ghz"]["plugins_txt_entries"]) == 60


def test_plugins_txt_without_rows(tmp_path, run):
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": b"nothing useful\n\xff\xfe"})
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2 and e["ghz"]["plugins_txt_entries"] == []
    assert "no line in the expected" in e["message"]


def test_no_plugins_txt_message_unchanged(tmp_path):
    p = W.make_ghz(tmp_path / "none.ghz", None)
    with pytest.raises(GhxError) as ei:
        read_manifest(p)
    assert str(ei.value).endswith("its plug-ins cannot be listed without opening it.")
    assert "ghz" not in ei.value.detail


def test_markdown_error_for_hostile_plugins_txt_is_one_line(tmp_path, run):
    txt = plugins_txt(("11111111-1111-2222-3333-444455556666", "1.0", "| x |\u2028## Fake heading"))
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": txt})
    code, out, _ = run(p)
    assert code == 2
    line = next(l for l in out.splitlines() if l.startswith("Not read:"))
    assert "Fake heading" in line and not any(l.startswith("## Fake") for l in out.splitlines())
