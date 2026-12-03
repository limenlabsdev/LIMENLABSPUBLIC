"""Grasshopper 2 .ghz: plug-in requirements read from Requirements.root.

Every .ghz here is synthetic (tests/ghz_writer.py). Real public samples are only read by the
opt-in test at the end (GHXDEPS_REAL_GHZ=folder); they are not part of the repository.
"""

from __future__ import annotations

import json
import os
import struct
import urllib.parse
import zipfile
from pathlib import Path

import pytest

import ghz_writer as W
from ghxdeps import cli, diff, ghz, groups, scripts
from ghxdeps.manifest import GhxError, Library, identity, read_manifest

import make_fixtures as mf

SRC = "https://yak.example.test"


def vurl(name):
    return f"{SRC}/versions/" + urllib.parse.quote(name, safe="")


class Fake:
    def __init__(self, routes=None):
        self.routes, self.calls = dict(routes or {}), []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        if url not in self.routes:
            return 404, b"{}"
        status, body = self.routes[url]
        return status, json.dumps(body).encode()


def jrun(run, *args):
    code, out, err = run(*args, "--format", "json")
    return code, json.loads(out), err


@pytest.fixture()
def tp(tmp_path):
    return W.sample(tmp_path / "tp.ghz")


# ---- F-1/F-2 reading and mapping -----------------------------------------------------------

def test_core_only_file_is_read(tmp_path):
    p = W.make_ghz(tmp_path / "core.ghz", W.requirements(W.core_rows()))
    m = read_manifest(p)
    assert m.source_format == "ghz"
    assert [(l.name, l.version, l.core, l.object_types) for l in m.libraries] == [
        ("Curve Geometry", "9.1.26314.9001", True, 1), ("Display", "9.1.26314.9001", True, 1),
        ("Grasshopper", "9.1.26314.9001", True, 7)]
    lib = m.libraries[2]
    assert lib.gh2_id == W.gid(100).hex() and len(lib.gh2_id) == 32
    assert (lib.id, lib.author, lib.assembly_version, lib.assembly_full_name) == ("", "", "", "")
    assert m.ghz == {"archive_version": 2, "requirements_entry": "Requirements.root",
                     "requirements_count": 3, "document_parsed": False}
    assert m.components == {} and m.file_references == [] and m.clusters == 0


def test_third_party_rows_come_first(tp):
    m = read_manifest(tp)
    assert [l.name for l in m.libraries] == ["Example Plugin", "Curve Geometry", "Display", "Grasshopper"]
    ex = m.libraries[0]
    assert ex.core is False and ex.version == "1.2.3.4" and ex.object_types == 3


def test_library_dict_keys_only_for_ghz_rows(tp):
    d = read_manifest(tp).libraries[0].to_dict()
    assert d == {"name": "Example Plugin", "version": "1.2.3.4", "assembly_version": "", "assembly_full_name": "",
                 "author": "", "id": "", "gh2_id": W.gid(500).hex(),
                 "gh2_guid": "00000000-01f4-0000-0000-000000000000", "core": False, "object_types": 3}
    gh1 = Library("A", "1", "", "", "", "")
    assert set(gh1.to_dict()) == {"name", "version", "assembly_version", "assembly_full_name", "author", "id"}


def test_cli_json(tp, run):
    code, doc, err = jrun(run, tp)
    assert code == 0 and err == "" and doc["errors"] == []
    (f,) = doc["files"]
    assert f["format"] == "ghz" and f["source_format"] == "ghz"
    assert f["ghz"]["requirements_count"] == 4 and f["ghz"]["document_parsed"] is False
    assert f["container"]["requirements_parsed"] is True
    assert [l["core"] for l in f["libraries"]] == [False, True, True, True]
    assert doc["schema_version"] == "1.2"


def test_cli_markdown_core_section(tp, run):
    code, out, _ = run(tp)
    assert code == 0
    assert "1 definition(s) read, 0 not read." in out
    sec = out[out.index("(Grasshopper 2 .ghz, Requirements.root)"):]
    third, core = sec.index("| Example Plugin |"), sec.index("Shipped with Grasshopper")
    assert third < core < sec.index("| Grasshopper |")
    assert "| Plug-in | Version | Core | Object types | GH2 id (GUID) |" in out
    assert "Document.root is not read" in out


def test_unknown_leaf_kept(tmp_path):
    rows = [W.plugin(0, "X", core=False, extra=[W.leaf("author", W.STRING, "Someone"),
                                                W.leaf("flags", W.INT32, 7)])]
    m = read_manifest(W.make_ghz(tmp_path / "u.ghz", W.requirements(rows)))
    assert m.libraries[0].to_dict()["unknown_fields"] == {"author": "Someone", "flags": 7}


def test_missing_objects_is_null(tmp_path):
    m = read_manifest(W.make_ghz(tmp_path / "o.ghz", W.requirements([W.plugin(0, "X", objects=None)])))
    assert m.libraries[0].object_types is None


def test_empty_requirements(tmp_path, run):
    p = W.make_ghz(tmp_path / "e.ghz", W.requirements([]))
    m = read_manifest(p)
    assert m.libraries == [] and m.ghz["requirements_count"] == 0
    assert run(p)[0] == 0


def test_renamed_ghx_zip_is_read(tmp_path):
    p = W.sample(tmp_path / "renamed.ghx")
    assert read_manifest(p).source_format == "ghz"


def test_names_are_sanitised(tmp_path):
    rows = [W.plugin(0, "Evil\x1b[31m\u202eName", core=False)]
    lib = read_manifest(W.make_ghz(tmp_path / "s.ghz", W.requirements(rows))).libraries[0]
    assert "\x1b" not in lib.name and "\u202e" not in lib.name


# ---- F-3/F-4 identity, allowlist, yak, installed ---------------------------------------------

def test_identity_is_gh2_id(tp):
    lib = read_manifest(tp).libraries[0]
    assert identity(lib)[:2] == ("gh2", W.gid(500).hex())


def test_allowlist_by_name_third_party_only(tp, run):
    code, out, _ = run(tp, "--allow", "Nothing")
    assert code == 1 and "Not on the allowlist: Example Plugin." in out
    assert run(tp, "--allow", "example plugin")[0] == 0


def test_allow_by_gh2_id_does_not_match(tp, run):
    assert run(tp, "--allow", W.gid(500).hex())[0] == 1


def test_yak_one_lookup_by_name(tp, run, monkeypatch):
    fake = Fake({vurl("Example Plugin"): (200, [{"version": "1.2.3", "prerelease": False, "name": "example-plugin",
                                                 "distributions": [{"rhino_version": "rh9_0", "platform": "win"}]}])})
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    code, doc, _ = jrun(run, tp, "--yak", "--yak-source", SRC, "--fail-on", "no-rh9-build", "--fail-on", "not-found")
    assert fake.calls == [vurl("Example Plugin")]
    assert code == 0
    recs = {r["name"]: r for r in doc["readiness"]["libraries"]}
    assert recs["Example Plugin"]["status"] == "rh9_build" and recs["Example Plugin"]["yak_match"] == "name"
    assert recs["Grasshopper"]["status"] == "core"


def test_yak_not_found_fails_for_third_party_only(tp, tmp_path, run, monkeypatch):
    monkeypatch.setattr(cli, "_make_opener", lambda: Fake())
    assert run(tp, "--yak", "--yak-source", SRC, "--fail-on", "not-found")[0] == 1
    core = W.make_ghz(tmp_path / "c.ghz", W.requirements(W.core_rows()))
    fake = Fake()
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    assert run(core, "--yak", "--yak-source", SRC, "--fail-on", "not-found", "--fail-on", "no-rh9-build")[0] == 0
    assert fake.calls == []


def test_installed_not_applied(tp, tmp_path, run):
    inst = tmp_path / "installed.txt"
    inst.write_text("Something Else\n", encoding="utf-8")
    code, doc, _ = jrun(run, tp, "--installed", inst, "--fail-on", "missing")
    assert code == 0
    for r in doc["readiness"]["libraries"]:
        assert r["installed"] is None and "not applied" in r["installed_note"]


# ---- F-5 missing requirements, F-7 other commands -------------------------------------------

def test_no_requirements_entry(tmp_path, run):
    p = W.make_ghz(tmp_path / "old.ghz", None)
    with pytest.raises(GhxError) as ei:
        read_manifest(p)
    msg = str(ei.value)
    assert "without a Requirements.root entry" in msg and "cannot be listed without opening it" in msg
    assert run(p)[0] == 2


def test_plugins_txt_listed(tmp_path, run):
    txt = "\n".join(f"line {i}\x1b" for i in range(60)).encode()
    p = W.make_ghz(tmp_path / "old.ghz", None, extra={"Plugins.txt": txt})
    code, doc, _ = jrun(run, p)
    (e,) = doc["errors"]
    assert code == 2 and len(e["ghz"]["plugins_txt"]) == 50 and e["ghz"]["plugins_txt"][0] == "line 0?"


def test_requirements_in_subfolder_only_is_not_used(tmp_path):
    p = W.make_ghz(tmp_path / "sub.ghz", W.requirements(W.core_rows()), req_name="x/Requirements.root")
    with pytest.raises(GhxError, match="without a Requirements.root entry"):
        read_manifest(p)


def test_case_insensitive_fallback(tmp_path):
    p = W.make_ghz(tmp_path / "ci.ghz", W.requirements(W.core_rows()), req_name="requirements.ROOT")
    assert read_manifest(p).ghz["requirements_entry"] == "requirements.ROOT"


def test_other_commands_still_not_parsed(tp, capsys):
    assert groups.main([str(tp)]) == 2
    assert "Grasshopper 2 .ghz" in capsys.readouterr().err
    assert scripts.main([str(tp)]) == 2


# ---- F-6 diff ---------------------------------------------------------------------------------

def test_diff_added_plugin_and_version_change(tmp_path, capsys):
    a = W.sample(tmp_path / "a.ghz")
    b = W.sample(tmp_path / "b.ghz", third_party=(("Example Plugin", (1, 3, 0, 0)), ("Second Plugin", (2, 0, 0, 0))))
    assert diff.main([str(a), str(b), "--json", "--check"]) == 1
    changes = json.loads(capsys.readouterr().out)
    by = {c["name"]: c for c in changes}
    assert by["Example Plugin"]["before"] == "1.2.3.4" and by["Example Plugin"]["after"] == "1.3.0.0"
    assert by["Second Plugin"]["before"] is None and by["Second Plugin"]["after"] == "2.0.0.0"
    assert len(changes) == 2
    assert diff.main([str(a), str(b)]) == 0
    out = capsys.readouterr().out
    assert 'plugin gh2_id=' in out and "1.2.3.4 -> 1.3.0.0" in out and "absent -> 2.0.0.0" in out


def test_diff_ghz_vs_ghx_never_pairs(tmp_path, capsys):
    a = tmp_path / "a.ghx"
    a.write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    b = W.sample(tmp_path / "b.ghz")
    assert diff.main([str(a), str(b), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err.count("never paired") == 1
    kinds = {c["kind"] for c in json.loads(captured.out)}
    assert {"library", "plugin"} <= kinds


# ---- §6 fail closed ------------------------------------------------------------------------------

def _bad(tmp_path, req: bytes, name="bad.ghz"):
    p = W.make_ghz(tmp_path / name, req)
    with pytest.raises(GhxError) as ei:
        read_manifest(p)
    msg = str(ei.value)
    assert "Requirements.root could not be read" in msg and "did not parse the requirements" in msg
    return msg


def test_every_truncation_fails_with_offset(tmp_path):
    good = W.requirements(W.core_rows() + [W.plugin(3, "Example Plugin", core=False)])
    for n in range(len(good)):
        msg = _bad(tmp_path, good[:n], f"t{n}.ghz")
        assert "byte" in msg


def test_trailing_bytes(tmp_path):
    assert "trailing" in _bad(tmp_path, W.requirements(W.core_rows()) + b"\x00")


@pytest.mark.parametrize("req, word", [
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0)], kind=3), "node kind"),
    (W.node("Requirements", -1, [W.leaf("count", 0x10, 0, raw=b"")]), "type"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("x", -4, 0, raw=W.i32(0))]), "type"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0)], leaf_count=-1), "leaf count"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0)], leaf_count=65), "leaf count"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0)], node_count=-1), "node count"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 10_001)], node_count=10_001), "node count"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0),
                                 W.leaf("ids", W.ID_ARRAY, None, raw=W.i32(100_001))]), "array"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("ids", W.ID_ARRAY, None, raw=W.i32(-1))]),
     "array"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("s", W.STRING, "x" * 4097)]), "string"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("s", W.STRING, None, raw=b"\x02\xff\xfe")]),
     "UTF-8"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("s", W.STRING, None,
                                                                       raw=b"\xff\xff\xff\xff\xff\x01")]), "string"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 2)], [W.plugin(0, "A")]), "count"),
    (W.node("Requirements", -1, [], [W.plugin(0, "A")]), "count"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 1)], [W.node("other", 0, [])]), "plugin"),
    (W.node("Elsewhere", -1, [W.leaf("count", W.INT32, 0)]), "Requirements"),
    (W.node("Requirements", -1, [W.leaf("count", W.INT32, 0), W.leaf("count", W.INT32, 0)]), "twice"),
    (W.node("Requirements", -1, [W.leaf("count", W.STRING, "0")]), "count"),
])
def test_limits_and_unknown_structure(tmp_path, req, word):
    msg = _bad(tmp_path, req)
    assert word in msg and "byte" in msg


@pytest.mark.parametrize("drop", ["name", "version", "core", "id"])
def test_missing_required_plugin_field(tmp_path, drop):
    leaves = {"core": W.leaf("core", W.BOOL, True), "id": W.leaf("id", W.ID, W.gid(1)),
              "name": W.leaf("name", W.STRING, "A"), "version": W.leaf("version", W.VERSION, (1, 2, 3, 4))}
    del leaves[drop]
    req = W.requirements([W.node("plugin", 0, list(leaves.values()))])
    assert drop in _bad(tmp_path, req)


def test_wrong_type_for_known_field(tmp_path):
    req = W.requirements([W.node("plugin", 0, [W.leaf("core", W.INT32, 1), W.leaf("id", W.ID, W.gid(1)),
                                               W.leaf("name", W.STRING, "A"),
                                               W.leaf("version", W.VERSION, (1, 2, 3, 4))])])
    assert "core" in _bad(tmp_path, req)


def test_depth_limit(tmp_path):
    inner = W.node("n", 0, [])
    for _ in range(9):
        inner = W.node("n", 0, [], [inner])
    req = W.node("Requirements", -1, [W.leaf("count", W.INT32, 0)], [inner])
    assert "depth" in _bad(tmp_path, req)


def test_oversized_entry_refused(tmp_path):
    big = W.requirements(W.core_rows()) + b"\x00" * (ghz.MAX_REQUIREMENTS_BYTES + 1)
    msg = _bad(tmp_path, big)
    assert "1 MiB" in msg or "larger" in msg


def test_ratio_guard(tmp_path):
    p = W.make_ghz(tmp_path / "bomb.ghz", b"\x00" * 600_000)
    with pytest.raises(GhxError, match="compression ratio"):
        read_manifest(p)


def test_declared_size_lie_is_caught_while_inflating(tmp_path):
    p = W.make_ghz(tmp_path / "lie.ghz", b"\x02" + b"A" * (2 * 1024 * 1024), compression=zipfile.ZIP_STORED)
    data = bytearray(p.read_bytes())
    # Shrink the declared uncompressed size in the central directory to 100 bytes.
    for pos in [i for i in range(len(data)) if data[i:i + 4] == b"PK\x01\x02"]:
        name_len = struct.unpack_from("<H", data, pos + 28)[0]
        if data[pos + 46:pos + 46 + name_len] == b"Requirements.root":
            struct.pack_into("<L", data, pos + 24, 100)
    p.write_bytes(bytes(data))
    with pytest.raises(GhxError):
        read_manifest(p)


def test_encrypted_entry_refused(tmp_path):
    p = W.make_ghz(tmp_path / "enc.ghz", W.requirements(W.core_rows()), compression=zipfile.ZIP_STORED)
    data = bytearray(p.read_bytes())
    for sig, flag_at in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        start = 0
        while (pos := data.find(sig, start)) >= 0:
            data[pos + flag_at] |= 1
            start = pos + 4
    p.write_bytes(bytes(data))
    with pytest.raises(GhxError, match="encrypted"):
        read_manifest(p)


def test_no_traceback_on_cli(tmp_path, run):
    p = W.make_ghz(tmp_path / "b.ghz", b"\x02\x05")
    code, _, err = run(p)
    assert code == 2 and "Traceback" not in err


# ---- GH1 unchanged ---------------------------------------------------------------------------------

def test_gh1_json_has_no_ghz_keys(fx, run):
    code, doc, _ = jrun(run, fx["two_plugins.ghx"])
    assert "schema_version" not in doc
    f = doc["files"][0]
    assert "format" not in f and "ghz" not in f and "container" not in f
    assert all("core" not in l and "gh2_id" not in l for l in f["libraries"])


# ---- opt-in: real public samples (not committed) ----------------------------------------------

REAL = os.environ.get("GHXDEPS_REAL_GHZ")


@pytest.mark.skipif(not REAL, reason="set GHXDEPS_REAL_GHZ to a folder of real .ghz samples")
def test_real_samples():
    files = sorted(Path(REAL).glob("*.ghz"))
    assert files
    rows = 0
    for f in files:
        m = read_manifest(f)
        assert m.libraries and all(l.core for l in m.libraries)
        rows += len(m.libraries)
    assert rows > 0
