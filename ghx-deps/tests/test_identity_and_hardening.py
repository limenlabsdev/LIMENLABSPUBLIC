"""Library identity for null-Id libraries, list-file decoding, and Yak transport,
cache and argument hardening.

Every name, GUID and response body here is invented. The network is never used:
fake openers stand in for the Yak server (the redirect tests in
``test_redirects.py`` use a server on 127.0.0.1 only).
"""

from __future__ import annotations

import codecs
import http.client
import json
import urllib.parse
import urllib.request
import zipfile

import pytest

from ghxdeps import cli, container, yak
from ghxdeps.manifest import NULL_ID, Library, display_name, has_id, identity, match_keys
from ghxdeps.readiness import classify, resolve
from ghxdeps.yak import MAX_BODY, YakClient

import make_fixtures as mf

SRC = "https://yak.example.invalid"
TOOL_ID = "eeeeeeee-0000-4000-8000-000000000001"


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a test tried to open a real network connection")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", boom)
    monkeypatch.setattr(yak.time, "sleep", lambda s: None)


class Fake:
    """opener(url, headers, timeout): a fixed answer per URL (or one for every URL)."""

    def __init__(self, routes=None, default=None):
        self.routes, self.default, self.calls = dict(routes or {}), default, []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        answer = self.routes.get(url, self.default)
        if answer is None:
            return 404, b"{}"
        if isinstance(answer, BaseException):
            raise answer
        status, body = answer
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()


def vurl(name):
    return f"{SRC}/versions/" + urllib.parse.quote(name, safe="")


def dist(rh, platform="win"):
    return {"rhino_version": rh, "platform": platform}


def ver(version, *dists, prerelease=False):
    return {"version": version, "prerelease": prerelease, "distributions": list(dists)}


def lib(name, lid, asm):
    full = f"{asm}, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null" if asm else ""
    return Library(name=name, version="1.0", assembly_version="1.0.0.0", assembly_full_name=full, author="", id=lid)


def _lib_chunk(i, name, lid, asm):
    full = f"{asm}, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null" if asm else ""
    return (f'<chunk name="Library" index="{i}"><items count="6">{mf._s("AssemblyFullName", full)}'
            f'{mf._s("AssemblyVersion", "1.0.0.0")}{mf._s("Author", "")}{mf._s("Id", lid, 9, "gh_guid")}'
            f'{mf._s("Name", name)}{mf._s("Version", "1.0")}</items></chunk>')


def ghx_with(libs) -> str:
    """A synthetic .ghx whose GHALibraries are (name, id, assembly simple name) triples, in file order."""
    base = mf.ghx([], [mf.SLIDER])
    chunks = "".join(_lib_chunk(i, *x) for i, x in enumerate(libs))
    return base.replace('<chunks count="0"></chunks>', f'<chunks count="{len(libs)}">{chunks}</chunks>', 1)


GHPY = ("", NULL_ID, "GhPython")
ASMTOOL = ("", NULL_ID, "ExampleAsmTool")


@pytest.fixture()
def two_null(tmp_path):
    def make(order=(GHPY, ASMTOOL), name="two_null_id.ghx"):
        p = tmp_path / name
        p.write_text(ghx_with(list(order)), encoding="utf-8")
        return p
    return make


def jrun(run, *args):
    code, out, err = run(*args, "--format", "json")
    return code, json.loads(out) if out.strip() else None, err


# ---- identity helpers (pure) ----------------------------------------------------------------

def test_identity_helpers():
    gh, tool, named = lib(*GHPY), lib(*ASMTOOL), lib("Example Nest", TOOL_ID.upper(), "ExampleNest")
    assert not has_id(gh) and not has_id(lib("x", "not-a-guid", "x")) and has_id(named)
    assert identity(gh) != identity(tool)
    assert identity(gh) == ("asm", "", "ghpython")
    assert identity(named) == ("id", TOOL_ID, "Example Nest")
    assert match_keys(gh) == {"ghpython"}
    assert match_keys(named) == {"example nest", "examplenest", TOOL_ID}
    assert NULL_ID not in match_keys(gh) and "" not in match_keys(gh)
    assert display_name(gh) == "GhPython" and display_name(named) == "Example Nest"
    assert display_name(lib("", TOOL_ID, "")) == TOOL_ID


# ---- readiness must not merge different null-Id libraries ---------------------------------

@pytest.mark.parametrize("order", [(GHPY, ASMTOOL), (ASMTOOL, GHPY)], ids=["ghpython-first", "tool-first"])
def test_null_id_null_id_libraries_are_separate_records_and_fail_on_missing_hits(two_null, run, tmp_path, order):
    g = two_null(order)
    inst = tmp_path / "installed.txt"
    inst.write_text("# nothing third-party installed\n", encoding="utf-8")
    code, doc, _ = jrun(run, g, "--installed", inst, "--fail-on", "missing")
    assert code == 1, "the third-party null-Id library is not installed: the gate must fail"
    recs = {r["assembly"]: r for r in doc["readiness"]["libraries"]}
    assert set(recs) == {"GhPython", "ExampleAsmTool"}
    assert recs["GhPython"]["status"] == "bundled" and recs["GhPython"]["installed"] is True
    assert recs["ExampleAsmTool"]["installed"] is False
    inst.write_text("ExampleAsmTool\n", encoding="utf-8")
    assert run(g, "--installed", inst, "--fail-on", "missing")[0] == 0


def test_null_id_readiness_md_names_the_missing_library(two_null, run, tmp_path):
    inst = tmp_path / "installed.txt"
    inst.write_text("", encoding="utf-8")
    code, out, _ = run(two_null(), "--installed", inst, "--fail-on", "missing")
    assert code == 1 and "Not in the installed list: ExampleAsmTool." in out


def test_null_id_yak_lookup_runs_for_the_third_party_null_id_library(two_null, run, monkeypatch):
    fake = Fake({vurl("ExampleAsmTool"): (200, [ver("1.0.0", dist("rh8_0"))])})
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    code, doc, _ = jrun(run, two_null(), "--yak", "--yak-source", SRC, "--fail-on", "no-rh9-build")
    assert code == 1
    recs = {r["assembly"]: r for r in doc["readiness"]["libraries"]}
    assert recs["GhPython"]["status"] == "bundled"
    assert recs["ExampleAsmTool"]["status"] == "older_only" and recs["ExampleAsmTool"]["match"] == "name"
    assert fake.calls == [vurl("ExampleAsmTool")]  # no /search for the null Id


def test_merged_records_carry_all_assembly_names_and_name_lookup_tries_them(tmp_path, run, monkeypatch):
    # Same Id and Name, recorded once without and once with an assembly name: one record, both kept.
    a, b = tmp_path / "a.ghx", tmp_path / "b.ghx"
    a.write_text(ghx_with([("Example Kit", TOOL_ID, "")]), encoding="utf-8")
    b.write_text(ghx_with([("Example Kit", TOOL_ID, "ExampleKitComponents")]), encoding="utf-8")
    search = f"{SRC}/search?q=" + urllib.parse.quote(f"guid:{TOOL_ID}", safe="")
    fake = Fake({search: (200, []), vurl("ExampleKitComponents"): (200, [ver("2.0.0", dist("rh9_0"))])})
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    code, doc, _ = jrun(run, a, b, "--yak", "--yak-source", SRC)
    (rec,) = doc["readiness"]["libraries"]
    assert rec["assemblies"] == ["ExampleKitComponents"] and rec["assembly"] == "ExampleKitComponents"
    assert rec["status"] == "rh9_build" and len(rec["used_by"]) == 2


# ---- allowlist identity --------------------------------------------------------------------

def test_allowlist_allow_by_assembly_name(two_null, run):
    code, doc, _ = jrun(run, two_null(), "--allow", "GhPython")
    assert code == 1 and doc["files"][0]["not_allowed"] == ["ExampleAsmTool"]
    code, out, _ = run(two_null(), "--allow", "GhPython")
    assert "Not on the allowlist: ExampleAsmTool." in out
    assert run(two_null(), "--allow", "GhPython", "--allow", "exampleasmtool")[0] == 0


def test_allowlist_null_id_allows_nothing_and_notes_once(two_null, run, tmp_path):
    code, doc, err = jrun(run, two_null(), "--allow", NULL_ID)
    assert code == 1 and doc["files"][0]["not_allowed"] == ["ExampleAsmTool", "GhPython"]
    assert err.count("null Id") == 1
    lst = tmp_path / "allow.txt"
    lst.write_text("GhPython\n" + NULL_ID + "\n", encoding="utf-8")
    code, out, err = run(two_null(), "--allowlist", lst)
    assert code == 1 and "Not on the allowlist: ExampleAsmTool." in out
    assert err.count("null Id") == 1 and "line 2" in err and "GhPython" in err


def test_markdown_never_prints_an_empty_library_name(two_null, run):
    _, out, _ = run(two_null(), "--allow", NULL_ID)
    assert "| GhPython |" in out and "| ExampleAsmTool |" in out
    assert "|  |" not in out and ": , ." not in out and "(no name)" not in out


# ---- list-file encodings ------------------------------------------------------------------

ENCODINGS = {
    "utf-8": ("utf-8", b""), "utf-8-bom": ("utf-8", codecs.BOM_UTF8),
    "utf-16le-bom": ("utf-16-le", codecs.BOM_UTF16_LE), "utf-16be-bom": ("utf-16-be", codecs.BOM_UTF16_BE),
    "utf-32le-bom": ("utf-32-le", codecs.BOM_UTF32_LE),
}


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize("enc", list(ENCODINGS))
@pytest.mark.parametrize("flag", ["--allowlist", "--installed"])
def test_list_files_decode_by_bom(two_null, run, tmp_path, enc, newline, flag):
    codec, bom = ENCODINGS[enc]
    lst = tmp_path / "list.txt"
    lst.write_bytes(bom + newline.join(["ExampleAsmTool", "# comment", "GhPython", ""]).encode(codec))
    extra = ["--fail-on", "missing"] if flag == "--installed" else []
    code, out, err = run(two_null(), flag, lst, *extra)
    assert (code, err) == (0, "")


@pytest.mark.parametrize("flag", ["--allowlist", "--installed"])
def test_undecodable_list_file_exits_2_with_message(two_null, run, tmp_path, flag):
    lst = tmp_path / "ansi.txt"
    lst.write_bytes("Caf\u00e9Tools\r\n".encode("cp1252"))
    code, out, err = run(two_null(), flag, lst)
    assert code == 2 and out == ""
    assert "is not UTF-8 or UTF-16 text. Save it as UTF-8 (PowerShell: -Encoding utf8)." in err
    assert "Traceback" not in err


# ---- transport errors become lookup_failed ------------------------------------------------

@pytest.mark.parametrize("exc", [http.client.IncompleteRead(b"[{"), http.client.BadStatusLine("garbage"),
                                 http.client.LineTooLong("header line")], ids=lambda e: type(e).__name__)
def test_http_client_exceptions_are_retried_then_lookup_failed(exc):
    fake = Fake(default=exc)
    rec = resolve(lib("Example Tool", TOOL_ID, "ExampleTool"), YakClient(source=SRC, opener=fake))
    assert rec["status"] == "lookup_failed" and "network error" in rec["error"] and len(fake.calls) == 3


@pytest.mark.parametrize("exc", [http.client.IncompleteRead(b""), http.client.BadStatusLine("x")])
def test_http_client_exceptions_exit_codes(tmp_path, run, monkeypatch, exc):
    g = tmp_path / "t.ghx"
    g.write_text(ghx_with([("Example Tool", TOOL_ID, "ExampleTool")]), encoding="utf-8")
    monkeypatch.setattr(cli, "_make_opener", lambda: Fake(default=exc))
    code, out, err = run(g, "--yak", "--yak-source", SRC)
    assert code == 0 and "lookup_failed" in out and "Traceback" not in err
    assert run(g, "--yak", "--yak-source", SRC, "--fail-on", "no-rh9-build")[0] == 2


@pytest.mark.parametrize("body", [b"[" * 100000, b" " * (MAX_BODY + 1)], ids=["nested-json", "over-8mib"])
def test_bad_bodies_fail_after_one_request(body):
    fake = Fake(default=(200, body))
    rec = resolve(lib("Example Tool", TOOL_ID, "ExampleTool"), YakClient(source=SRC, opener=fake))
    assert rec["status"] == "lookup_failed" and len(fake.calls) == 1
    assert ("not valid JSON" in rec["error"]) if body.startswith(b"[") else ("larger than 8 MiB" in rec["error"])


# ---- only validated responses are cached --------------------------------------------------

def test_wrong_shape_is_not_cached_and_next_run_recovers(tmp_path):
    cache = tmp_path / "cache"
    bad = Fake({vurl("ExampleTool"): (200, {"unexpected": "object"})})
    rec = resolve(lib("", NULL_ID, "ExampleTool"), YakClient(source=SRC, opener=bad, cache_dir=cache))
    assert rec["status"] == "lookup_failed"
    assert not cache.exists() or not list(cache.glob("*.json"))
    good = Fake({vurl("ExampleTool"): (200, [ver("1.0.0", dist("rh9_0"))])})
    rec = resolve(lib("", NULL_ID, "ExampleTool"), YakClient(source=SRC, opener=good, cache_dir=cache))
    assert rec["status"] == "rh9_build" and len(good.calls) == 1 and len(list(cache.glob("*.json"))) == 1


def test_corrupted_cache_is_a_miss_online_and_lookup_failed_offline(tmp_path):
    cache = tmp_path / "cache"
    good = Fake({vurl("ExampleTool"): (200, [ver("1.0.0", dist("rh9_0"))])})
    resolve(lib("", NULL_ID, "ExampleTool"), YakClient(source=SRC, opener=good, cache_dir=cache))
    (entry,) = cache.glob("*.json")
    doc = json.loads(entry.read_text(encoding="utf-8"))
    doc["data"] = [{"version": 3}]          # valid JSON, wrong shape
    entry.write_text(json.dumps(doc), encoding="utf-8")
    offline = Fake()
    rec = resolve(lib("", NULL_ID, "ExampleTool"), YakClient(source=SRC, opener=offline, cache_dir=cache, offline=True))
    assert rec["status"] == "lookup_failed" and offline.calls == []
    again = Fake({vurl("ExampleTool"): (200, [ver("1.0.0", dist("rh9_0"))])})
    rec = resolve(lib("", NULL_ID, "ExampleTool"), YakClient(source=SRC, opener=again, cache_dir=cache))
    assert rec["status"] == "rh9_build" and len(again.calls) == 1


# ---- arguments -----------------------------------------------------------------------------

@pytest.fixture()
def one(tmp_path):
    g = tmp_path / "t.ghx"
    g.write_text(ghx_with([("Example Tool", TOOL_ID, "ExampleTool")]), encoding="utf-8")
    return g


@pytest.mark.parametrize("args,needle", [
    (["--yak-max-age", "nan"], "--yak-max-age"),
    (["--yak-max-age", "inf"], "--yak-max-age"),
    (["--yak-max-age", "-1"], "--yak-max-age"),
    (["--yak-source", "ftp://x"], "--yak-source"),
    (["--yak-source", "file:///etc"], "--yak-source"),
    (["--yak-source", "yak.rhino3d.com"], "--yak-source"),
    (["--target-rhino", "100"], "--target-rhino"),
    (["--target-rhino", "0"], "--target-rhino"),
])
def test_bad_arguments_exit_2_without_traceback(one, run, monkeypatch, args, needle):
    monkeypatch.setattr(cli, "_make_opener", lambda: pytest.fail("no lookup may start"))
    code, out, err = run(one, "--yak", *args)
    assert code == 2 and needle in err and "Traceback" not in err and out == ""


def test_yak_cache_pointing_at_a_file_exits_2(one, run, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_make_opener", lambda: pytest.fail("no lookup may start"))
    f = tmp_path / "not-a-dir"
    f.write_text("x", encoding="utf-8")
    code, _, err = run(one, "--yak", "--yak-source", SRC, "--yak-cache", f)
    assert code == 2 and "--yak-cache" in err and "not a writable directory" in err


def test_yak_cache_unwritable_exits_2(one, run, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_make_opener", lambda: pytest.fail("no lookup may start"))

    def denied(d):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(cli, "_probe_writable", denied)
    code, _, err = run(one, "--yak", "--yak-source", SRC, "--yak-cache", tmp_path / "c")
    assert code == 2 and "not a writable directory" in err


def test_yak_offline_needs_an_existing_cache_dir(one, run, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_make_opener", lambda: pytest.fail("no lookup may start"))
    code, _, err = run(one, "--yak", "--yak-offline", "--yak-cache", tmp_path / "missing")
    assert code == 2 and "does not exist" in err


def test_valid_cache_and_http_source_are_accepted(one, run, tmp_path, monkeypatch):
    fake = Fake(default=(200, []))
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    code, _, err = run(one, "--yak", "--yak-source", "http://127.0.0.1:9", "--yak-cache", tmp_path / "new" / "c",
                       "--yak-max-age", "0")
    assert code == 0 and err == "" and (tmp_path / "new" / "c").is_dir()


# ---- versions without builds --------------------------------------------------------------

def test_empty_newest_version_is_ignored():
    status, build, latest = classify([ver("3.0.0"), ver("2.0.0", dist("rh8_0"))], target=9)
    assert status == "older_only" and build is None and latest == "2.0.0"


def test_all_versions_empty_is_no_builds_and_hits_fail_on(one, run, monkeypatch):
    assert classify([ver("3.0.0"), ver("2.0.0")], target=9)[0] == "no_builds"
    search = f"{SRC}/search?q=" + urllib.parse.quote(f"guid:{TOOL_ID}", safe="")
    fake = Fake({search: (200, []), vurl("Example Tool"): (200, [ver("1.0.0")])})
    monkeypatch.setattr(cli, "_make_opener", lambda: fake)
    code, doc, _ = jrun(run, one, "--yak", "--yak-source", SRC, "--fail-on", "no-rh9-build")
    assert code == 1 and doc["readiness"]["libraries"][0]["status"] == "no_builds"


# ---- capped zip entry count ----------------------------------------------------------------

def test_ghz_entry_count_capped(tmp_path, run):
    z = tmp_path / "huge.ghz"
    with zipfile.ZipFile(z, "w", compression=zipfile.ZIP_STORED) as zf:
        for i in range(container.MAX_ENTRIES + 5):
            zf.writestr(f"e/{i}", b"")
    code, doc, _ = jrun(run, z)
    (e,) = doc["errors"]
    assert code == 2 and e["container"]["entry_count_capped"] is True
    assert e["container"]["entry_count"] == container.MAX_ENTRIES and "at least 100000 entries" in e["message"]


def test_small_ghz_is_not_capped(tmp_path, run):
    z = tmp_path / "small.ghz"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("Requirements.root", b"\x00")
    code, doc, _ = jrun(run, z)
    assert doc["errors"][0]["container"]["entry_count_capped"] is False
