"""Cluster-aware reading: nested ClusterDocument archives in .gh and .ghx (synthetic fixtures only)."""

import json
import xml.etree.ElementTree as ET
import zlib

import pytest

import cluster_builder as B
import ghbin_writer as W
from ghxdeps import read_manifest
from ghxdeps.diff import compare
from ghxdeps.ghio_binary import Limits, parse_gh_bytes
from ghxdeps.manifest import GhxError

FORMS = ("gh", "ghx")
MARKER = "SECRET-MARKER-9f3c"


def _plug_in_cluster_def():
    inner = B.document([B.obj("Thing", B.GUID_PLUGIN)], [B.library("PlugA", B.GUID_PLUGIN, "2.1.0.0")])
    return B.definition([B.obj("Slider", B.GUID_SLIDER), B.cluster_object(inner)])


@pytest.mark.parametrize("form", FORMS)
def test_cluster_only_library_is_merged_and_flagged(tmp_path, form):
    m = read_manifest(B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form))
    assert [(lib.name, lib.version, lib.cluster_only) for lib in m.libraries] == [("PlugA", "2.1.0.0", True)]
    assert m.libraries[0].to_dict()["cluster_only"] is True
    s = m.cluster_scan
    assert (s.enabled, s.documents, s.max_depth, s.libraries, s.only_libraries) == (True, 1, 1, 1, 1)
    assert s.only_components == [("Thing", B.GUID_PLUGIN)]


@pytest.mark.parametrize("form", FORMS)
def test_top_level_counts_are_not_changed_by_clusters(tmp_path, form):
    path = B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form)
    full, top = read_manifest(path), read_manifest(path, clusters=False)
    assert full.object_count == top.object_count == 2
    assert full.components == top.components and full.clusters == top.clusters == 1
    assert top.libraries == [] and top.cluster_scan.enabled is False and top.cluster_scan.documents == 0


def test_gh_and_ghx_give_the_same_cluster_scan(tmp_path):
    root = _plug_in_cluster_def()
    a, b = (read_manifest(B.write(root, tmp_path / f"a.{f}", f)) for f in FORMS)
    assert a.cluster_scan == b.cluster_scan and a.libraries == b.libraries


@pytest.mark.parametrize("form", FORMS)
def test_library_at_both_levels_is_listed_once_and_not_flagged(tmp_path, form):
    lib = B.library("PlugA", B.GUID_PLUGIN)
    inner = B.document([B.obj("Thing", B.GUID_PLUGIN)], [lib])
    root = B.definition([B.cluster_object(inner)], [lib])
    m = read_manifest(B.write(root, tmp_path / f"a.{form}", form))
    assert [(x.name, x.cluster_only) for x in m.libraries] == [("PlugA", False)]
    assert m.cluster_scan.libraries == 1 and m.cluster_scan.only_libraries == 0
    assert "cluster_only" not in m.libraries[0].to_dict()


@pytest.mark.parametrize("form", FORMS)
def test_nested_clusters_count_every_level(tmp_path, form):
    root = B.definition([B.cluster_object(B.nested(3, B.library("Deep", B.GUID_PLUGIN)))])
    m = read_manifest(B.write(root, tmp_path / f"a.{form}", form))
    assert (m.cluster_scan.documents, m.cluster_scan.max_depth) == (3, 3)
    assert [x.name for x in m.libraries] == ["Deep"] and m.libraries[0].cluster_only
    assert m.cluster_scan.components[("Leaf", B.GUID_SLIDER)] == 1
    assert m.cluster_scan.components[("Cluster", B.GUID_CLUSTER)] == 2   # the two inner clusters


@pytest.mark.parametrize("form", FORMS)
def test_scripts_and_file_paths_inside_clusters(tmp_path, form):
    path_item = ("Path", "gh_string", "C:/data/site.3dm")
    top_item = ("Path", "gh_string", "C:/data/top.csv")
    inner = B.document([B.obj("Python 3 Script", B.GUID_PLUGIN, path_item)])
    root = B.definition([B.obj("Panel", B.GUID_SLIDER, top_item), B.cluster_object(inner)])
    m = read_manifest(B.write(root, tmp_path / f"a.{form}", form))
    assert dict(m.cluster_scan.script_components) == {"Python 3 Script": 1}
    assert m.script_components == {}               # top-level script counts stay top-level only
    assert m.file_references == ["C:/data/site.3dm", "C:/data/top.csv"]
    assert m.cluster_scan.file_references == ["C:/data/site.3dm"]


@pytest.mark.parametrize("form", FORMS)
def test_definition_without_clusters_reports_an_empty_scan(tmp_path, form):
    m = read_manifest(B.write(B.definition([B.obj("Slider", B.GUID_SLIDER)]), tmp_path / f"a.{form}", form))
    assert m.cluster_scan.enabled and m.cluster_scan.documents == 0 and m.cluster_scan.max_depth == 0


def test_default_node_limit_is_one_million():
    assert Limits().max_total_nodes == 1_000_000


def test_plain_byte_arrays_are_still_not_kept():
    # only a ClusterDocument item is opened; other byte arrays stay length-only
    inner = B.document([B.obj("Thing", B.GUID_PLUGIN)])
    cl = B.cluster_object(inner)
    cl.find("chunks/chunk/items/item[@name='ClusterDocument']").set("name", "ON_Data")
    root, warnings = parse_gh_bytes(W.tree_to_gh(B.definition([cl])))
    assert root.find(".//cluster") is None and warnings == []


# ---- hostile / damaged clusters: always an error, never a partial result ----

def _damaged(payload):
    return B.definition([B.obj("Slider", B.GUID_SLIDER), B.raw_cluster_object(payload)])


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("name, payload, expect", [
    ("garbage", b"\x00\x01\x02not deflate at all" * 5, "decompression failed"),
    ("truncated_stream", W.deflate(W.encode_chunk(B.document([B.obj("T", B.GUID_PLUGIN)])))[:-6], "truncated"),
    ("empty", b"", "truncated"),
    ("bad_structure", W.deflate(b"\x05Hello" + b"\xff" * 30), "negative item count"),
])
def test_unreadable_cluster_raises(tmp_path, form, name, payload, expect):
    path = B.write(_damaged(payload), tmp_path / f"a.{form}", form)
    with pytest.raises(GhxError) as exc:
        read_manifest(path)
    assert "cluster 1 (nesting level 1) could not be read" in str(exc.value)
    assert expect in str(exc.value)
    assert read_manifest(path, clusters=False).cluster_scan.enabled is False   # top level still readable on request


def test_error_text_never_contains_file_content(tmp_path):
    inner = B.document([B.obj(MARKER, B.GUID_PLUGIN)])
    good = W.encode_chunk(inner)
    cut = good[:-12]                                  # damaged after the marker text was written
    for payload in (W.deflate(cut), W.deflate(MARKER.encode() * 3), MARKER.encode()):
        path = B.write(_damaged(payload), tmp_path / "m.gh", "gh")
        with pytest.raises(GhxError) as exc:
            read_manifest(path)
        assert MARKER not in str(exc.value)


@pytest.mark.parametrize("form", FORMS)
def test_depth_bomb_is_refused(tmp_path, form):
    root = B.definition([B.cluster_object(B.nested(20))])
    path = B.write(root, tmp_path / f"a.{form}", form)
    with pytest.raises(GhxError) as exc:
        read_manifest(path)
    assert "nested deeper than the reader's limit of 16 cluster levels" in str(exc.value)
    m = read_manifest(path, limits=Limits(max_cluster_depth=25))
    assert m.cluster_scan.max_depth == 20


def test_depth_limit_is_exact(tmp_path):
    path = B.write(B.definition([B.cluster_object(B.nested(4))]), tmp_path / "a.gh", "gh")
    assert read_manifest(path, limits=Limits(max_cluster_depth=4)).cluster_scan.documents == 4
    with pytest.raises(GhxError):
        read_manifest(path, limits=Limits(max_cluster_depth=3))


def _chunk_chain(depth):
    """A chunk with ``depth`` single-child chunks below it."""
    leaf = B.chunk(f"Deep{depth}")
    for i in range(depth - 1, -1, -1):
        leaf = B.chunk(f"Deep{i}", chunks=[leaf])
    return leaf


def test_deep_cluster_nesting_does_not_use_python_stack(tmp_path):
    # 16 cluster levels, each also ~60 chunk levels deep: clusters are opened from a queue,
    # so the Python stack never holds more than one archive's chunk depth
    inner = B.document([B.obj("Leaf", B.GUID_SLIDER)])
    for _ in range(15):
        inner = B.document([B.cluster_object(inner)])
        inner.find("chunks").append(_chunk_chain(60))
    path = B.write(B.definition([B.cluster_object(inner)]), tmp_path / "a.gh", "gh")
    assert read_manifest(path).cluster_scan.max_depth == 16


@pytest.mark.parametrize("form", FORMS)
def test_inflated_bytes_budget_is_shared_across_clusters(tmp_path, form):
    ballast = [B.obj(f"Obj{i}", B.GUID_SLIDER, ("Description", "gh_string", "x" * 300), index=i) for i in range(40)]
    root = B.definition([B.cluster_object(B.document(ballast)) for _ in range(6)])
    path = B.write(root, tmp_path / f"a.{form}", form)
    one = len(W.encode_chunk(B.document(ballast)))
    assert read_manifest(path, limits=Limits(max_inflated_bytes=one * 7 + 20_000)).cluster_scan.documents == 6
    with pytest.raises(GhxError) as exc:
        read_manifest(path, limits=Limits(max_inflated_bytes=one * 4))
    assert "all cluster archives in the file count together" in str(exc.value)


@pytest.mark.parametrize("form", FORMS)
def test_node_budget_is_shared_across_clusters(tmp_path, form):
    inner = B.document([B.obj(f"O{i}", B.GUID_SLIDER, index=i) for i in range(30)])
    root = B.definition([B.cluster_object(inner) for _ in range(5)])
    path = B.write(root, tmp_path / f"a.{form}", form)
    # each cluster has ~100 nodes; one fits under 400, five do not
    assert read_manifest(path, limits=Limits(max_total_nodes=2000)).cluster_scan.documents == 5
    with pytest.raises(GhxError) as exc:
        read_manifest(path, limits=Limits(max_total_nodes=300))
    assert "items and chunks" in str(exc.value)


@pytest.mark.parametrize("form", FORMS)
def test_cluster_count_limit(tmp_path, form):
    inner = B.document([B.obj("T", B.GUID_PLUGIN)])
    root = B.definition([B.cluster_object(inner, index=i) for i in range(5)])
    path = B.write(root, tmp_path / f"a.{form}", form)
    assert read_manifest(path, limits=Limits(max_clusters=5)).cluster_scan.documents == 5
    with pytest.raises(GhxError, match="more than 4 cluster archives"):
        read_manifest(path, limits=Limits(max_clusters=4))


def test_inflate_bomb_inside_a_cluster_is_stopped(tmp_path):
    bomb = zlib.compressobj(9, zlib.DEFLATED, -15)
    payload = bomb.compress(b"\x00" * (20 * 1024 * 1024)) + bomb.flush()
    path = B.write(_damaged(payload), tmp_path / "bomb.gh", "gh")
    with pytest.raises(GhxError, match="inflates to more than 1048576 bytes"):
        read_manifest(path, limits=Limits(max_inflated_bytes=1024 * 1024))


def test_invalid_base64_in_ghx_is_an_error(tmp_path):
    root = _plug_in_cluster_def()
    for stream in root.iter("stream"):
        stream.text = "!!not base64!!"
    path = B.write(root, tmp_path / "a.ghx", "ghx")
    with pytest.raises(GhxError, match="not valid base64"):
        read_manifest(path)


def test_empty_cluster_stream_in_ghx_is_an_error(tmp_path):
    root = B.definition([B.cluster_object(B.document())])
    for stream in root.iter("stream"):
        stream.text = ""
    with pytest.raises(GhxError, match="cluster 1 .* could not be read"):
        read_manifest(B.write(root, tmp_path / "a.ghx", "ghx"))



# ---- a .ghx ClusterDocument item that is malformed is never skipped silently ----

def _ghx_cluster_item(root):
    return root.find(".//item[@name='ClusterDocument']")


def test_ghx_cluster_item_without_stream_is_an_error(tmp_path):
    root = _plug_in_cluster_def()
    item = _ghx_cluster_item(root)
    item.remove(item.find("stream"))
    path = B.write(root, tmp_path / "a.ghx", "ghx")
    with pytest.raises(GhxError) as exc:
        read_manifest(path)
    assert "cluster 1 (nesting level 1) could not be read" in str(exc.value)
    assert "no <stream> data" in str(exc.value)
    assert read_manifest(path, clusters=False).cluster_scan.enabled is False   # top level still readable on request


def test_ghx_cluster_item_without_type_code_is_read(tmp_path):
    root = _plug_in_cluster_def()
    del _ghx_cluster_item(root).attrib["type_code"]
    m = read_manifest(B.write(root, tmp_path / "a.ghx", "ghx"))
    assert [(lib.name, lib.cluster_only) for lib in m.libraries] == [("PlugA", True)]
    assert m.cluster_scan.documents == 1


@pytest.mark.parametrize("code", ["10", "", "twenty"])
def test_ghx_cluster_item_with_another_type_code_is_an_error(tmp_path, code):
    root = _plug_in_cluster_def()
    _ghx_cluster_item(root).set("type_code", code)
    with pytest.raises(GhxError) as exc:
        read_manifest(B.write(root, tmp_path / "a.ghx", "ghx"))
    assert "cluster 1 (nesting level 1) could not be read" in str(exc.value)
    assert "not the byte-array type code 20" in str(exc.value)
    assert MARKER not in str(exc.value) and "twenty" not in str(exc.value)   # no file content in messages


def test_ghx_second_malformed_cluster_item_is_named_by_position(tmp_path):
    inner = B.document([B.obj("Thing", B.GUID_PLUGIN)])
    root = B.definition([B.cluster_object(inner, index=0), B.cluster_object(inner, index=1)])
    second = root.findall(".//item[@name='ClusterDocument']")[1]
    second.remove(second.find("stream"))
    with pytest.raises(GhxError, match=r"cluster 2 \(nesting level 1\) could not be read"):
        read_manifest(B.write(root, tmp_path / "a.ghx", "ghx"))


# ---- CLI ----

def _json(run, *args):
    code, out, err = run(*args, "--format", "json")
    return code, json.loads(out), err


@pytest.mark.parametrize("form", FORMS)
def test_cli_json_has_cluster_scan_and_flags_the_library(run, tmp_path, form):
    path = B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form)
    code, doc, _ = _json(run, path)
    assert code == 0
    f = doc["files"][0]
    assert f["libraries"][0]["name"] == "PlugA" and f["libraries"][0]["cluster_only"] is True
    cs = f["cluster_scan"]
    assert (cs["enabled"], cs["documents"], cs["max_depth"], cs["object_count"]) == (True, 1, 1, 1)
    assert cs["cluster_only_components"] == [{"name": "Thing", "guid": B.GUID_PLUGIN}]
    assert cs["cluster_only_libraries"] == 1
    assert f["object_count"] == 2          # top-level keys unchanged


def test_cli_markdown_mentions_clusters(run, tmp_path):
    code, out, _ = run(B.write(_plug_in_cluster_def(), tmp_path / "a.gh", "gh"))
    assert code == 0
    assert "PlugA (only inside clusters)" in out
    assert "1 cluster archive(s) opened, nested up to 1 level(s)" in out


def test_cli_no_clusters_flag_reads_top_level_only(run, tmp_path):
    path = B.write(_plug_in_cluster_def(), tmp_path / "a.gh", "gh")
    code, doc, _ = _json(run, path, "--no-clusters")
    f = doc["files"][0]
    assert code == 0 and f["libraries"] == [] and f["cluster_scan"]["enabled"] is False
    _, out, _ = run(path, "--no-clusters")
    assert "Cluster contents were not read (--no-clusters)" in out


@pytest.mark.parametrize("form", FORMS)
def test_cli_unreadable_cluster_is_exit_2_not_a_pass(run, tmp_path, form):
    path = B.write(_damaged(b"\x01garbage" * 4), tmp_path / f"bad.{form}", form)
    allow = tmp_path / "allow.txt"
    allow.write_text("PlugA\n")
    code, out, _ = run(path, "--allowlist", allow)
    assert code == 2 and "Not read" in out and "cluster 1 (nesting level 1) could not be read" in out
    code, doc, _ = _json(run, path)
    assert code == 2 and doc["files"] == [] and "could not be read" in doc["errors"][0]["message"]
    assert run(path, "--no-clusters")[0] == 0



@pytest.mark.parametrize("damage", ["no_stream", "other_type_code"])
def test_cli_malformed_ghx_cluster_item_is_exit_2_not_a_pass(run, tmp_path, damage):
    root = _plug_in_cluster_def()
    item = root.find(".//item[@name='ClusterDocument']")
    if damage == "no_stream":
        item.remove(item.find("stream"))
    else:
        item.set("type_code", "10")
    path = B.write(root, tmp_path / "bad.ghx", "ghx")
    allow = tmp_path / "allow.txt"
    allow.write_text("Nothing\n")
    code, out, _ = run(path, "--allowlist", allow)
    assert code == 2 and "Not read" in out and "cluster 1 (nesting level 1) could not be read" in out
    code, doc, _ = _json(run, path)
    assert code == 2 and doc["files"] == [] and "could not be read" in doc["errors"][0]["message"]
    assert run(path, "--no-clusters")[0] == 0


def test_cli_ghx_cluster_item_without_type_code_hits_the_allowlist_gate(run, tmp_path):
    root = _plug_in_cluster_def()
    del root.find(".//item[@name='ClusterDocument']").attrib["type_code"]
    path = B.write(root, tmp_path / "a.ghx", "ghx")
    allow = tmp_path / "allow.txt"
    allow.write_text("Nothing\n")
    assert run(path, "--allowlist", allow)[0] == 1
    allow.write_text("PlugA\n")
    assert run(path, "--allowlist", allow)[0] == 0


def test_cli_one_bad_cluster_file_does_not_hide_the_good_one(run, tmp_path):
    good = B.write(_plug_in_cluster_def(), tmp_path / "good.gh", "gh")
    bad = B.write(_damaged(b"nope"), tmp_path / "bad.gh", "gh")
    code, doc, _ = _json(run, good, bad)
    assert code == 2 and len(doc["files"]) == 1 and len(doc["errors"]) == 1


@pytest.mark.parametrize("form", FORMS)
def test_allowlist_sees_cluster_only_plugin(run, tmp_path, form):
    path = B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form)
    other = tmp_path / "allow.txt"
    other.write_text("SomethingElse\n")
    assert run(path, "--allowlist", other)[0] == 1
    other.write_text("PlugA\n")
    assert run(path, "--allowlist", other)[0] == 0
    assert run(path, "--allowlist", other, "--no-clusters")[0] == 0


@pytest.mark.parametrize("form", FORMS)
def test_installed_check_sees_cluster_only_plugin(run, tmp_path, form):
    path = B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form)
    inst = tmp_path / "installed.txt"
    inst.write_text("Other\n")
    code, doc, _ = _json(run, path, "--installed", inst, "--fail-on", "missing")
    assert code == 1
    rec = doc["readiness"]["libraries"][0]
    assert rec["name"] == "PlugA" and rec["installed"] is False
    inst.write_text("PlugA\n")
    assert run(path, "--installed", inst, "--fail-on", "missing")[0] == 0


# ---- ghx-deps-diff ----

def _diff_run(capsys, *args):
    from ghxdeps.diff import main
    code = main([str(a) for a in args])
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.parametrize("form", FORMS)
def test_diff_reports_cluster_only_changes(capsys, tmp_path, form):
    before = B.write(B.definition([B.cluster_object(B.document([B.obj("Thing", B.GUID_PLUGIN)]))]),
                     tmp_path / f"b.{form}", form)
    after = B.write(_plug_in_cluster_def(), tmp_path / f"a.{form}", form)
    code, out, _ = _diff_run(capsys, before, after, "--check")
    assert code == 1
    assert "library" in out and "PlugA" in out
    assert 'cluster_component name="Thing"' not in out      # present before and after, unchanged
    code, out, _ = _diff_run(capsys, before, before, "--check")
    assert code == 0 and "No dependency changes." in out


def test_diff_between_gh_and_ghx_of_the_same_definition_is_clean(capsys, tmp_path):
    root = _plug_in_cluster_def()
    gh, ghx = B.write(root, tmp_path / "a.gh", "gh"), B.write(root, tmp_path / "a.ghx", "ghx")
    assert _diff_run(capsys, gh, ghx, "--check")[0] == 0


def test_diff_cluster_component_count_change(tmp_path):
    one = B.definition([B.cluster_object(B.document([B.obj("Thing", B.GUID_PLUGIN)]))])
    two = B.definition([B.cluster_object(B.document([B.obj("Thing", B.GUID_PLUGIN), B.obj("Thing", B.GUID_PLUGIN)]))])
    changes = compare(read_manifest(B.write(one, tmp_path / "1.gh", "gh")), read_manifest(B.write(two, tmp_path / "2.gh", "gh")))
    assert [(c["kind"], c["name"], c["before"], c["after"]) for c in changes] == [("cluster_component", "Thing", 1, 2)]


def test_diff_unreadable_cluster_is_exit_2(capsys, tmp_path):
    good = B.write(_plug_in_cluster_def(), tmp_path / "g.gh", "gh")
    bad = B.write(_damaged(b"zzzz"), tmp_path / "b.gh", "gh")
    code, _, err = _diff_run(capsys, good, bad)
    assert code == 2 and "cluster 1 (nesting level 1) could not be read" in err


# ---- a binary .gh ClusterDocument item with a non-byte-array type code ----

def _retype_cluster_item(item, code):
    """Give a ClusterDocument item another type code (with a value that type can encode)."""
    for child in list(item):
        item.remove(child)
    item.set("type_code", str(code))
    item.set("type_name", W.TYPES[code][0])
    if code == 10:
        item.text = MARKER
    elif code == 3:
        item.text = "7"
    elif code == 21:
        ET.SubElement(item, "stream", length="2")
    return item


@pytest.mark.parametrize("code", [10, 3, 21])
def test_gh_cluster_item_with_another_type_code_is_an_error(tmp_path, code):
    root = _plug_in_cluster_def()
    _retype_cluster_item(_ghx_cluster_item(root), code)
    path = B.write(root, tmp_path / "a.gh", "gh")
    with pytest.raises(GhxError) as exc:
        read_manifest(path)
    assert "cluster 1 (nesting level 1) could not be read" in str(exc.value)
    assert "not the byte-array type code 20" in str(exc.value)
    assert MARKER not in str(exc.value)                                        # no file content in messages
    assert read_manifest(path, clusters=False).cluster_scan.enabled is False   # top level still readable on request


def test_gh_nested_cluster_item_with_another_type_code_is_an_error(tmp_path):
    level2 = B.document([B.obj("Thing", B.GUID_PLUGIN)])
    level1 = B.document([B.cluster_object(level2)])
    # the level-2 ClusterDocument lives inside level 1's deflated bytes, so retype it before encoding level 1
    _retype_cluster_item(level1.find(".//item[@name='ClusterDocument']"), 10)
    root = B.definition([B.cluster_object(level1)])
    with pytest.raises(GhxError, match=r"cluster 2 \(nesting level 2\) could not be read: .*type code 20"):
        read_manifest(B.write(root, tmp_path / "a.gh", "gh"))


def test_gh_parse_bytes_rejects_retyped_cluster_item_only_when_clusters_are_read():
    root = _plug_in_cluster_def()
    _retype_cluster_item(_ghx_cluster_item(root), 10)
    raw = W.tree_to_gh(root)
    with pytest.raises(Exception, match="type code 20"):
        parse_gh_bytes(raw)
    tree, _ = parse_gh_bytes(raw, clusters=False)
    assert tree.find(".//item[@name='ClusterDocument']").get("type_code") == "10"


def test_cli_retyped_gh_cluster_item_is_exit_2_not_a_pass(run, tmp_path):
    root = _plug_in_cluster_def()
    _retype_cluster_item(_ghx_cluster_item(root), 10)
    path = B.write(root, tmp_path / "bad.gh", "gh")
    allow = tmp_path / "allow.txt"
    allow.write_text("Nothing\n")
    code, out, _ = run(path, "--allowlist", allow)
    assert code == 2 and "Not read" in out and "cluster 1 (nesting level 1) could not be read" in out
    code, doc, _ = _json(run, path)
    assert code == 2 and doc["files"] == [] and "type code 20" in doc["errors"][0]["message"]
    assert run(path, "--no-clusters")[0] == 0


def test_ghx_scripts_retyped_gh_cluster_item_is_exit_2(tmp_path, capsys):
    from ghxdeps.scripts import main as scripts_main
    root = _plug_in_cluster_def()
    _retype_cluster_item(_ghx_cluster_item(root), 10)
    path = B.write(root, tmp_path / "bad.gh", "gh")
    code = scripts_main([str(path), "--format", "json"])
    doc = json.loads(capsys.readouterr().out)
    assert code == 2 and doc["files"] == [] and "type code 20" in doc["errors"][0]["error"]
