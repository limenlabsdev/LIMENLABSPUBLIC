"""Readiness lookup (--yak) and pre-open check (--installed).

All Yak responses here are hand-written JSON with invented package names and
GUIDs. The network is never used: every test injects a fake opener, and an
autouse fixture makes any real urllib call fail the test.
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request

import pytest

from ghxdeps import cli, yak
from ghxdeps.manifest import Library
from ghxdeps.readiness import NULL_ID, classify, load_bundled, resolve
from ghxdeps.yak import YakClient, YakLookupError

import make_fixtures as mf

SRC = "https://yak.example.invalid"
NEST_ID = "dddddddd-0000-4000-8000-000000000001"
TOOLS_ID = "dddddddd-0000-4000-8000-000000000002"
DUP_ID = "dddddddd-0000-4000-8000-000000000003"
GONE_ID = "dddddddd-0000-4000-8000-000000000004"


def dist(rh, platform="win"):
    return {"rhino_version": rh, "platform": platform, "filename": f"x-{rh}-{platform}.yak"}


def ver(version, *dists, prerelease=False, name="ExampleNest"):
    return {"name": name, "version": version, "prerelease": prerelease, "distributions": list(dists)}


NEST_VERSIONS = [ver("2.0.0", dist("rh9_0", "win"), dist("rh9_0", "mac"), dist("rh8_0", "win")),
                 ver("1.0.0", dist("rh8_0", "win"))]
TOOLS_VERSIONS = [ver("0.5.0", dist("rh7_0", "win"), dist("rh8_0", "win"), name="example-tools")]


class FakeServer:
    """Callable opener: routes (url) -> list of (status, body) responses, logs calls."""

    def __init__(self, routes=None):
        self.routes = {k: list(v) for k, v in (routes or {}).items()}
        self.calls: list[str] = []
        self.headers: list[dict] = []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        self.headers.append(headers)
        queue = self.routes.get(url)
        if not queue:
            return 404, b'{"error": "not found"}'
        status, body = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(status, Exception):
            raise status
        return status, body if isinstance(body, bytes) else json.dumps(body).encode()


def search_url(gid):
    return f"{SRC}/search?q=" + urllib.parse.quote(f"guid:{gid}", safe="")


def versions_url(name):
    return f"{SRC}/versions/" + urllib.parse.quote(name, safe="")


def standard_routes():
    return {
        search_url(NEST_ID): [(200, [{"name": "ExampleNest", "version": "2.0.0"}])],
        versions_url("ExampleNest"): [(200, NEST_VERSIONS)],
        search_url(TOOLS_ID): [(200, [])],
        versions_url("example-tools"): [(200, TOOLS_VERSIONS)],
        search_url(DUP_ID): [(200, [{"name": "ExampleA"}, {"name": "ExampleB"}])],
        search_url(GONE_ID): [(200, [])],
    }


@pytest.fixture(autouse=True)
def no_real_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("a test tried to open a real network connection")
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(urllib.request.OpenerDirector, "open", boom)  # the Yak opener uses build_opener()
    monkeypatch.setattr(yak.time, "sleep", lambda s: None)


def client(server, **kw):
    return YakClient(source=SRC, opener=server, **kw)


def lib(name, lid, asm=None):
    asm = asm if asm is not None else name
    return Library(name=name, version="1.0", assembly_version="1.0.0.0",
                   assembly_full_name=f"{asm}, Version=1.0.0.0, Culture=neutral, PublicKeyToken=null" if asm else "",
                   author="", id=lid)


# ---- classification -------------------------------------------------

def test_classify_stable_rh9_build_reports_version_platforms_and_minor():
    status, build, latest = classify(NEST_VERSIONS, target=9)
    assert status == "rh9_build" and latest == "2.0.0"
    assert build == {"version": "2.0.0", "rhino_versions": ["rh9_0"], "platforms": ["mac", "win"],
                     "prerelease": False}


def test_classify_prerelease_only_and_with_prerelease_flag():
    vs = [ver("3.0.0-beta", dist("rh9_0"), prerelease=True), ver("2.0.0", dist("rh8_0"))]
    assert classify(vs, target=9)[0] == "rh9_prerelease_only"
    status, build, latest = classify(vs, target=9, prerelease=True)
    assert status == "rh9_build" and build["prerelease"] is True and latest == "2.0.0"


def test_classify_any_only_and_older_only():
    assert classify([ver("1.0", dist("any", "any"))], target=9)[0] == "any_only"
    assert classify([ver("1.0", dist("rh7_0"), dist("rh8_0"))], target=9)[0] == "older_only"


def test_classify_target_8():
    status, build, _ = classify(TOOLS_VERSIONS, target=8)
    assert status == "rh8_build" and build["rhino_versions"] == ["rh8_0"]


def test_classify_uses_newest_version_not_list_order():
    vs = [ver("1.9.0", dist("rh8_0")), ver("1.10.0", dist("rh9_0"))]
    status, build, latest = classify(vs, target=9)
    assert status == "rh9_build" and build["version"] == "1.10.0" and latest == "1.10.0"


# ---- resolution order -----------------------------------------

def test_resolve_by_id():
    s = FakeServer(standard_routes())
    r = resolve(lib("Nest Info", NEST_ID, "nest_core"), client(s), target=9)
    assert (r["status"], r["match"], r["packages"]) == ("rh9_build", "id", ["ExampleNest"])
    assert r["package_url"] == f"{SRC}/packages/ExampleNest"


def test_resolve_by_exact_name_after_id_miss():
    s = FakeServer(standard_routes())
    r = resolve(lib("example-tools", TOOLS_ID), client(s), target=9)
    assert (r["status"], r["match"], r["packages"]) == ("older_only", "name", ["example-tools"])


def test_resolve_by_assembly_name_when_library_name_misses():
    s = FakeServer(standard_routes())
    r = resolve(lib("Example Tools Info", TOOLS_ID, "example-tools"), client(s), target=9)
    assert r["match"] == "name" and r["packages"] == ["example-tools"]
    assert versions_url("Example Tools Info") in s.calls


def test_resolve_not_found_never_guesses():
    s = FakeServer(standard_routes())
    r = resolve(lib("Gone", GONE_ID), client(s), target=9)
    assert (r["status"], r["match"], r["packages"]) == ("not_found", None, [])
    # only exact lookups were made: guid search, then name
    assert s.calls == [search_url(GONE_ID), versions_url("Gone")]


def test_resolve_ambiguous_lists_all_and_picks_none():
    s = FakeServer(standard_routes())
    r = resolve(lib("Dup", DUP_ID), client(s), target=9)
    assert (r["status"], r["match"], r["packages"]) == ("ambiguous", "id", ["ExampleA", "ExampleB"])
    assert r["target_build"] is None


def test_null_id_and_bundled_make_no_http_call():
    s = FakeServer(standard_routes())
    c = client(s)
    for lb in (lib("Grasshopper", NULL_ID, ""), lib("", NULL_ID, "GhPython"),
               lib("Kangaroo2 Components", "dddddddd-0000-4000-8000-0000000000ff")):
        assert resolve(lb, c, target=9)["status"] == "bundled"
    assert s.calls == []


def test_bundled_list_has_sources():
    entries = load_bundled()
    assert {"grasshopper", "ghpython", "rhinocodeplugingh", "kangaroo2 components"} <= \
        {n.lower() for e in entries for n in e["names"]}
    assert all(e.get("source") for e in entries)


# ---- client: retries, schema checks, cache, offline ------

def test_retry_after_503_then_success():
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(503, b"busy"), (200, [{"name": "ExampleNest"}])]
    s = FakeServer(routes)
    assert client(s).search_guid(NEST_ID) == ["ExampleNest"]
    assert s.calls.count(search_url(NEST_ID)) == 2


def test_three_failures_give_lookup_failed():
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(503, b"busy")]
    s = FakeServer(routes)
    r = resolve(lib("Nest", NEST_ID), client(s), target=9)
    assert r["status"] == "lookup_failed" and "503" in r["error"]
    assert s.calls.count(search_url(NEST_ID)) == 3


def test_timeout_is_retried():
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(TimeoutError("timed out"), b""), (200, [{"name": "ExampleNest"}])]
    assert client(FakeServer(routes)).search_guid(NEST_ID) == ["ExampleNest"]


@pytest.mark.parametrize("body", [b"<html>maintenance</html>", {"unexpected": "shape"}, [{"no_name": 1}]])
def test_malformed_search_response_is_lookup_failed(body):
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(200, body)]
    r = resolve(lib("Nest", NEST_ID), client(FakeServer(routes)), target=9)
    assert r["status"] == "lookup_failed" and r["error"]


def test_malformed_versions_response_is_lookup_failed():
    routes = standard_routes()
    routes[versions_url("ExampleNest")] = [(200, [{"version": "1.0", "distributions": "rh9"}])]
    r = resolve(lib("Nest", NEST_ID), client(FakeServer(routes)), target=9)
    assert r["status"] == "lookup_failed"


def test_user_agent_and_memo_per_run():
    s = FakeServer(standard_routes())
    c = client(s)
    c.search_guid(NEST_ID)
    c.search_guid(NEST_ID.upper())
    assert s.calls == [search_url(NEST_ID)]
    assert s.headers[0]["User-Agent"].startswith("ghx-deps/")


def test_malformed_guid_is_not_searched():
    s = FakeServer(standard_routes())
    with pytest.raises(ValueError):
        client(s).search_guid("guid-ish")
    assert s.calls == []


def test_cache_second_run_makes_no_calls(tmp_path):
    s1 = FakeServer(standard_routes())
    resolve(lib("Nest", NEST_ID), client(s1, cache_dir=tmp_path), target=9)
    assert s1.calls
    files = list(tmp_path.glob("*.json"))
    doc = json.loads(files[0].read_text())
    assert doc["url"].startswith(SRC) and doc["fetched_at"].endswith("Z")
    s2 = FakeServer(standard_routes())
    r = resolve(lib("Nest", NEST_ID), client(s2, cache_dir=tmp_path), target=9)
    assert r["status"] == "rh9_build" and s2.calls == []


def test_cache_expired_entries_are_refetched(tmp_path):
    s1 = FakeServer(standard_routes())
    client(s1, cache_dir=tmp_path).search_guid(NEST_ID)
    s2 = FakeServer(standard_routes())
    client(s2, cache_dir=tmp_path, max_age_hours=0).search_guid(NEST_ID)
    assert s2.calls == [search_url(NEST_ID)]


def test_failures_are_not_cached(tmp_path):
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(503, b"busy")]
    with pytest.raises(YakLookupError):
        client(FakeServer(routes), cache_dir=tmp_path).search_guid(NEST_ID)
    assert list(tmp_path.glob("*.json")) == []


def test_offline_empty_cache_is_lookup_failed_without_network(tmp_path):
    s = FakeServer(standard_routes())
    r = resolve(lib("Nest", NEST_ID), client(s, cache_dir=tmp_path, offline=True), target=9)
    assert r["status"] == "lookup_failed" and "offline" in r["error"]
    assert s.calls == []


def test_offline_without_injected_opener_never_touches_urllib(tmp_path):
    c = YakClient(source=SRC, cache_dir=tmp_path, offline=True)  # default opener; urlopen would raise
    with pytest.raises(YakLookupError):
        c.versions("ExampleNest")


# ---- CLI --------------------------

NEST = ("Nest Info", "2.0", "2.0.0.0", "Example Author", NEST_ID)
TOOLS = ("example-tools", "0.5", "0.5.0.0", "", TOOLS_ID)
GONE = ("Gone Plugin", "1.0", "1.0.0.0", "", GONE_ID)
GH = ("Grasshopper", "1.0", "1.0.0.0", "", NULL_ID)


@pytest.fixture()
def defs(tmp_path):
    d = tmp_path / "defs"
    d.mkdir()
    for i, libs in enumerate(([NEST, TOOLS, GH], [NEST], [NEST, GONE])):
        (d / f"def{i}.ghx").write_text(mf.ghx(list(libs), [mf.SLIDER]), encoding="utf-8")
    return d


@pytest.fixture()
def fake(monkeypatch):
    server = FakeServer(standard_routes())
    monkeypatch.setattr(cli, "_make_opener", lambda: server)
    return server


def yak_args(*extra):
    return ["--yak", "--yak-source", SRC, *extra]


def test_no_new_flags_output_is_unchanged(fx, run):
    code, out, _ = run(fx["two_plugins.ghx"], "--format", "json")
    doc = json.loads(out)
    assert "readiness" not in doc and "schema_version" not in doc
    code_md, out_md, _ = run(fx["two_plugins.ghx"])
    assert "Readiness" not in out_md and code == code_md == 0


def test_yak_json_report(defs, run, fake):
    code, out, _ = run(defs, "--format", "json", *yak_args())
    assert code == 0
    doc = json.loads(out)
    assert doc["schema_version"] == "1.1"
    rd = doc["readiness"]
    assert rd["target_rhino"] == 9 and rd["source"] == SRC and rd["offline"] is False
    assert "not tested compatibility" in rd["note"]
    by = {r["name"]: r for r in rd["libraries"]}
    assert by["Nest Info"]["status"] == "rh9_build" and by["Nest Info"]["assembly"] == "Nest Info"
    assert sorted(by["Nest Info"]["used_by"]) == sorted(str(defs / f"def{i}.ghx") for i in range(3))
    assert by["example-tools"]["status"] == "older_only" and by["example-tools"]["match"] == "name"
    assert by["Gone Plugin"]["status"] == "not_found"
    assert by["Grasshopper"]["status"] == "bundled"
    assert all(r["installed"] is None for r in rd["libraries"])


def test_same_package_from_three_files_requested_once(defs, run, fake):
    run(defs, "--format", "json", *yak_args())
    assert fake.calls.count(search_url(NEST_ID)) == 1
    assert fake.calls.count(versions_url("ExampleNest")) == 1


def test_markdown_has_table_counts_and_disclaimer(defs, run, fake):
    code, out, _ = run(defs, *yak_args())
    assert "## Readiness (Rhino 9)" in out
    assert "Published builds, not tested compatibility." in out
    assert "| Library | Id | Yak package | Match | Status | Rhino 9 build | Platforms | Installed | Used by |" in out
    assert "1 rh9_build" in out and "1 not_found" in out
    assert "compatible" not in out.replace("not tested compatibility", "").replace("incompat", "")
    assert "Readiness (Rhino 9): " in out  # per-file line


def test_platform_flag_reports_coverage(defs, run, fake):
    routes = standard_routes()
    routes[versions_url("ExampleNest")] = [(200, [ver("2.0.0", dist("rh9_0", "win"))])]
    fake.routes = routes
    _, out, _ = run(defs, "--format", "json", *yak_args("--platform", "mac"))
    nest = next(r for r in json.loads(out)["readiness"]["libraries"] if r["name"] == "Nest Info")
    assert nest["target_build"]["platform_covered"] is False


def test_fail_on_no_build(defs, run, fake):
    code, _, _ = run(defs, *yak_args("--fail-on", "no-rh9-build"))
    assert code == 1  # example-tools is older_only


def test_fail_on_not_found(defs, run, fake):
    assert run(defs, *yak_args("--fail-on", "not-found"))[0] == 1


def test_lookup_failure_report_only_exits_0_but_gated_exits_2(defs, run, fake):
    routes = standard_routes()
    routes[search_url(NEST_ID)] = [(503, b"busy")]
    fake.routes = routes
    code, out, _ = run(defs, "--format", "json", *yak_args())
    assert code == 0 and "lookup_failed" in out
    fake.routes = {k: list(v) for k, v in routes.items()}
    assert run(defs, *yak_args("--fail-on", "no-rh9-build"))[0] == 2


def test_installed_check_offline(defs, run, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "_make_opener", lambda: pytest.fail("network used without --yak"))
    inst = tmp_path / "installed.txt"
    inst.write_text("# my machine\nNest Info\n" + TOOLS_ID.upper() + "\n", encoding="utf-8")
    code, out, _ = run(defs, "--format", "json", "--installed", inst)
    assert code == 0
    by = {r["name"]: r for r in json.loads(out)["readiness"]["libraries"]}
    assert by["Nest Info"]["installed"] is True and by["example-tools"]["installed"] is True
    assert by["Grasshopper"]["installed"] is True  # bundled counts as installed
    assert by["Gone Plugin"]["installed"] is False and by["Gone Plugin"]["status"] is None
    assert run(defs, "--installed", inst, "--fail-on", "missing")[0] == 1
    inst.write_text("Nest Info\nexample-tools\nGone Plugin\n", encoding="utf-8")
    code, out, _ = run(defs, "--installed", inst, "--fail-on", "missing")
    assert code == 0 and "## Readiness (Rhino 9)" in out


@pytest.mark.parametrize("args", [
    ["--fail-on", "missing"],                         # needs --installed
    ["--fail-on", "not-found"],                       # needs --yak
    ["--yak-offline"],                                # needs --yak
    ["--yak", "--fail-on", "no-rh8-build"],          # target is 9
    ["--yak", "--fail-on", "sometimes"],
    ["--installed", "/nonexistent/installed.txt"],
])
def test_bad_flag_combinations_exit_2(defs, run, fake, args):
    code, _, err = run(defs, *args)
    assert code == 2 and err


def test_target_rhino_8(defs, run, fake):
    code, out, _ = run(defs, "--format", "json", *yak_args("--target-rhino", "8", "--fail-on", "no-rh8-build"))
    by = {r["name"]: r for r in json.loads(out)["readiness"]["libraries"]}
    assert by["example-tools"]["status"] == "rh8_build" and by["Nest Info"]["status"] == "rh8_build"
    assert code == 0 or code == 1  # Gone Plugin is not_found, which also fails no-rh8-build
    assert code == 1


def test_fail_on_not_allowed_is_explicit_form_of_allowlist(defs, run, fake):
    assert run(defs, "--allow", "Nest Info", "--fail-on", "not-allowed")[0] == 1
    assert run(defs, "--allow", "Nest Info", "--allow", "example-tools", "--allow", "Gone Plugin",
               "--allow", "Grasshopper")[0] == 0


def test_without_new_flags_markdown_layout_is_the_010_layout(fx, run):
    """Only the version string may differ from 0.1.0 output (checked byte-for-byte
    against 0.1.0 when this change was made; here the 0.1.0 layout is pinned for two_plugins)."""
    _, out, _ = run(fx["two_plugins.ghx"])
    lines = out.splitlines()
    assert lines[0] == "1 definition(s) read, 0 not read. 2 distinct plug-in library version(s)."
    assert lines[4] == "## Plug-in libraries (all files)"
    assert not any(l.startswith("Readiness") for l in lines)


@pytest.mark.network
@pytest.mark.skipif(not __import__("os").environ.get("GHXDEPS_LIVE_YAK"),
                    reason="live Yak check is opt-in: set GHXDEPS_LIVE_YAK=1")
def test_live_yak_drift_check(monkeypatch):
    """Manual check: the public server still answers both endpoints in the expected shape.
    Uses one name only and asserts shape, not specific build data."""
    monkeypatch.undo()  # re-enable real urllib for this opt-in test
    c = YakClient()
    assert isinstance(c.search_guid("00000000-0000-4000-8000-000000000000"), list)
    assert c.versions("ghx-deps-test-no-such-package-0001") is None


def test_null_id_non_bundled_name_skips_id_search_but_tries_exact_name():
    # Null Id carries no identity, so the guid search is never sent (it would match an
    # unrelated package). The library name is still real, so the exact-name step runs.
    s = FakeServer(standard_routes())
    r = resolve(lib("example-tools", NULL_ID), client(s), target=9)
    assert (r["status"], r["match"], r["packages"]) == ("older_only", "name", ["example-tools"])
    assert s.calls == [versions_url("example-tools")]
    s = FakeServer(standard_routes())
    r = resolve(lib("Gone", NULL_ID), client(s), target=9)
    assert (r["status"], r["match"]) == ("not_found", None)
    assert s.calls == [versions_url("Gone")]
