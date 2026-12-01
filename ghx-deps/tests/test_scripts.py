"""ghx-scripts: script/package inventory (synthetic fixtures built by our own test writers only).

No third-party .gh/.ghx is committed. The type GUIDs and item layout follow public files read on
2026-12-01; the files built here were not saved by Grasshopper.
"""

import base64
import json
import os
import random
import stat
import xml.etree.ElementTree as ET

import pytest

import cluster_builder as B
import ghbin_writer as W
from ghxdeps.directives import parse_directives
from ghxdeps.manifest import GhxError
from ghxdeps.scripts import CODE_TYPES, EXPRESSION, HOPS, TRIGGER, ScriptLimits, main, read_scripts, sanitize

FORMS = ("gh", "ghx")
KIND_GUID = {kind: guid for guid, (kind, _l, _s) in CODE_TYPES.items()}
PY_SRC = "# r: compas_fab>=2\n# venv: workshop_fab2\nimport compas_fab\nprint('hi')\n"


def code_obj(kind, source=PY_SRC, name=None, nickname="Nick", instance="b4631747-c137-4ce9-9a00-000000000001",
             index=0, raw_text=None):
    """A code component Object in the item layout seen in public files for ``kind``."""
    guid = KIND_GUID[kind]
    store = CODE_TYPES[guid][2]
    items = [("NickName", "gh_string", nickname), ("InstanceGuid", "gh_guid", instance)]
    if store == "ghpython":
        items += [("CodeInput", "gh_string", source), ("InputIsPath", "gh_bool", "false")]
    elif store == "legacy":
        items += [("ScriptSource", "gh_string", source)]
    o = B.obj(name or kind, guid, *items, index=index)
    if store == "r8":
        text = raw_text if raw_text is not None else base64.b64encode(source.encode()).decode()
        script = B.chunk("Script", [("Text", "gh_string", text), ("Title", "gh_string", nickname)],
                         [B.chunk("LanguageSpec", [("Taxon", "gh_string", "*.*.python")])])
        container = o.find("chunks/chunk")
        box = ET.SubElement(container, "chunks", count="1")
        box.append(script)
    return o


def plain_obj(guid, name, *items, index=0):
    return B.obj(name, guid, ("NickName", "gh_string", name),
                 ("InstanceGuid", "gh_guid", "aaaaaaaa-0000-0000-0000-000000000000"), *items, index=index)


def write(tmp_path, objects, form, name="d"):
    return B.write(B.definition(objects), tmp_path / f"{name}.{form}", form)


def in_clusters(obj, depth):
    inner = B.document([obj])
    for _ in range(depth - 1):
        inner = B.document([B.cluster_object(inner, name="Inner")])
    return B.cluster_object(inner, name="Outer")


@pytest.fixture()
def cli(capsys):
    def _run(*args):
        code = main([str(a) for a in args])
        out = capsys.readouterr()
        return code, out.out, out.err
    return _run


# --- code components by type GUID --------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("kind", sorted(KIND_GUID))
def test_each_kind_found_at_top_level_and_cluster_depth_2(tmp_path, form, kind):
    path = write(tmp_path, [code_obj(kind), in_clusters(code_obj(kind, index=0), 2)], form)
    r = read_scripts(path)
    assert [c.kind for c in r.code] == [kind, kind]
    assert [len(c.cluster_path) for c in r.code] == [0, 2]
    assert r.code[0].source == r.code[1].source == PY_SRC
    assert (r.clusters, r.max_depth) == (2, 2)
    assert [d.provider for d in r.code[0].directives] == ["pip", "venv"]


@pytest.mark.parametrize("kind", sorted(KIND_GUID))
def test_sha256_is_the_same_in_gh_and_ghx(tmp_path, kind):
    shas = {form: read_scripts(write(tmp_path, [code_obj(kind)], form)).code[0].to_dict()["sha256"] for form in FORMS}
    assert shas["gh"] == shas["ghx"]
    assert len(shas["gh"]) == 64


@pytest.mark.parametrize("form", FORMS)
def test_renamed_user_object_is_listed_by_type_not_name(tmp_path, form):
    path = write(tmp_path, [code_obj("ghpython", name="DF Write EPW", nickname="WriteEPW")], form)
    c = read_scripts(path).code[0]
    assert (c.kind, c.name, c.nickname) == ("ghpython", "DF Write EPW", "WriteEPW")


@pytest.mark.parametrize("form", FORMS)
def test_unknown_object_with_script_items_is_reported_as_heuristic(tmp_path, form):
    o = B.obj("Mystery", "12345678-1234-1234-1234-123456789abc", ("ScriptSource", "gh_string", "x = 1"))
    c = read_scripts(write(tmp_path, [o], form)).code[0]
    assert (c.kind, c.heuristic, c.source) == ("unknown-code", True, "x = 1")
    assert c.to_dict()["heuristic"] is True


@pytest.mark.parametrize("form", FORMS)
def test_linked_ghpython_reports_the_path_and_no_directives(tmp_path, form):
    o = B.obj("GhPython Script", KIND_GUID["ghpython"], ("CodeInput", "gh_string", "C:\\code\\run.py"),
              ("InputIsPath", "gh_bool", "true"))
    d = read_scripts(write(tmp_path, [o], form)).code[0].to_dict()
    assert (d["embedded"], d["linked_path"], d["sha256"], d["directives"]) == (False, "C:\\code\\run.py", None, [])


@pytest.mark.parametrize("form", FORMS)
def test_trigger_hops_expression(tmp_path, form):
    objs = [plain_obj(TRIGGER, "Trigger", ("Interval", "gh_int32", "2000"), ("Target", "gh_guid", B.GUID_SLIDER),
                      index=0),
            plain_obj(HOPS, "Hops", ("RemoteDefinitionLocation", "gh_string", "https://example.org/solve.gh"),
                      ("SynchronousSolve", "gh_bool", "true"), index=1),
            plain_obj(EXPRESSION, "Expression", ("Expression", "gh_string", "x*2"), index=2)]
    r = read_scripts(write(tmp_path, objs, form))
    assert (r.triggers[0]["interval_ms"], r.triggers[0]["targets"]) == (2000, 1)
    assert (r.hops[0]["location_kind"], r.hops[0]["synchronous"]) == ("url", True)
    assert r.expressions[0]["expression"] == "x*2"
    assert r.code == []


# --- package references (examples from Rhino's "Script Package References" page, S64) ---------

DIRECTIVES = [
    ("#r: numpy", [("pip", "numpy", ["unpinned"])]),
    ("# r: compas_fab>=2", [("pip", "compas_fab>=2", ["unpinned"])]),
    ("#requirements: numpy, requests", [("pip", "numpy", ["unpinned"]), ("pip", "requests", ["unpinned"])]),
    ("#r: torch==2.4.1", [("pip", "torch==2.4.1", [])]),
    ("#r: numpy>=1.2", [("pip", "numpy>=1.2", ["unpinned"])]),
    ("#r: numpy >= 1.2, < 2", [("pip", "numpy>=1.2,<2", ["unpinned"])]),
    ('#r "pip: numpy"', [("pip", "numpy", ["unpinned"])]),
    ('#r "pip: requests[security]"', [("pip", "requests[security]", ["unpinned"])]),
    ('#r "pip: --editable /Users/me/dev/mylibrary"',
     [("pip", "--editable /Users/me/dev/mylibrary", ["editable", "local_path", "unpinned"])]),
    ('#r "pip: git+https://github.com/user/repo.git"',
     [("pip", "git+https://github.com/user/repo.git", ["git_url", "unpinned"])]),
    ('#r "pip: git+https://github.com/user/repo.git@9e3c1a2"',
     [("pip", "git+https://github.com/user/repo.git@9e3c1a2", ["git_url"])]),
    ('#r "pip: mypackage --index-url https://my.company.server/simple"',
     [("pip", "mypackage --index-url https://my.company.server/simple", ["custom_index", "unpinned"])]),
    ('#r "pip: mypackage --extra-index-url https://x.example/simple"',
     [("pip", "mypackage --extra-index-url https://x.example/simple", ["custom_index", "unpinned"])]),
    ('#r "pip: mypackage --no-index --find-links /Users/me/wheels"',
     [("pip", "mypackage --no-index --find-links /Users/me/wheels", ["local_path", "no_index", "unpinned"])]),
    ('#r "nuget: RestSharp, 110.2.0"', [("nuget", "RestSharp, 110.2.0", [])]),
    ('#r "nuget: Newtonsoft.Json, 13.0.3"', [("nuget", "Newtonsoft.Json, 13.0.3", [])]),
    ('#r "nuget: Newtonsoft.Json"', [("nuget", "Newtonsoft.Json", ["unpinned"])]),
    ('#r "yak: LunchBox, 2025.5.5"', [("yak", "LunchBox, 2025.5.5", [])]),
    ('#r "System.Text.Json.dll"', [("assembly", "System.Text.Json.dll", [])]),
    ('#r "/path/to/my/assemblies/MySharedAssembly.dll"',
     [("assembly", "/path/to/my/assemblies/MySharedAssembly.dll", ["local_path"])]),
    ('// r "C:\\libs\\Shared.dll"', [("assembly", "C:\\libs\\Shared.dll", ["local_path"])]),
    ("#wheel: /path/to/package.whl", [("wheel", "/path/to/package.whl", ["local_path"])]),
    ('#r "wheel: /path/to/package.whl"', [("wheel", "/path/to/package.whl", ["local_path"])]),
    ("# venv: workshop_fab2", [("venv", "workshop_fab2", [])]),
    ("# env: /shared/site-packages", [("env", "/shared/site-packages", [])]),
    ("# r: radius of the circle", [("unrecognised", "radius of the circle", [])]),
    ("#rx: numpy", []), ("#requirementsfoo: numpy", []), ("# region Inputs", []), ("# r is the radius", []),
    ("import numpy  # r: not at line start", []), ("x = '#r: numpy'", []),
]


@pytest.mark.parametrize("line,expected", DIRECTIVES)
def test_directive_table(line, expected):
    assert [(d.provider, d.spec, d.flags) for d in parse_directives(line)] == expected


def test_pep723_block_multiline_and_other_fields_ignored():
    src = '# /// script\n# requires-python = ">=3.9"\n# dependencies = [\n#   "numpy",\n#   \'requests==2.31\',\n# ]\n# ///\n'
    got = [(d.provider, d.spec, d.flags, d.line) for d in parse_directives(src)]
    assert got == [("pip", "numpy", ["pep723", "unpinned"], 4), ("pip", "requests==2.31", ["pep723"], 5)]


def test_long_lines_are_not_parsed_but_reported():
    d = parse_directives("#r: " + "a" * 5000)
    assert [(x.provider, x.flags) for x in d] == [("unrecognised", ["line_too_long"])]
    assert len(d[0].spec) == 200


def test_directive_parser_is_linear_on_pathological_lines():
    import time
    t = time.perf_counter()
    for line in ("#r: a" + ">" * 4000 + " ", "#r: " + "a," * 2000, '#r "' + "pip: " * 800, "# /// script\n" * 2000):
        parse_directives(line)
    assert time.perf_counter() - t < 2.0


# --- hostile input -------------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_invalid_base64_is_not_read(tmp_path, form, cli):
    path = write(tmp_path, [code_obj("python3-r8", raw_text="@@not base64@@")], form)
    with pytest.raises(GhxError, match="not valid base64"):
        read_scripts(path)
    code, out, err = cli(path)
    assert code == 2 and "NOT READ" in out and "Traceback" not in out + err


@pytest.mark.parametrize("form", FORMS)
def test_size_is_checked_before_decoding(tmp_path, form):
    big = base64.b64encode(b"x" * 300_000).decode()
    path = write(tmp_path, [code_obj("python3-r8", raw_text=big)], form)
    with pytest.raises(GhxError, match="more than 100000 bytes of source"):
        read_scripts(path, limits=ScriptLimits(max_source_bytes=100_000))
    objs = [code_obj("ghpython", "y" * 60_000, index=i) for i in range(3)]
    with pytest.raises(GhxError, match="in total"):
        read_scripts(write(tmp_path, objs, form, "t"), limits=ScriptLimits(100_000, 150_000))


def test_control_characters_and_ansi_are_replaced():
    assert sanitize("a\x1b[2Jb\x00c\u202ed\nx") == "a?b?c?d?x"
    assert sanitize("l1\n\tl2\x1b]0;title\x07", multiline=True) == "l1\n\tl2?"


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("fmt", ("text", "json", "md"))
def test_hostile_names_and_code_are_sanitised_in_every_format(tmp_path, form, fmt, cli):
    # XML 1.0 cannot carry ESC/BEL, so a .ghx can only hold the bidi override; a binary .gh holds all of them.
    evil = "\x1b[31mRED\x1b[0m\u202e\x07" if form == "gh" else "RED\u202eDER\u2066"
    path = write(tmp_path, [code_obj("ghpython", f"#r: pkg\nprint('{evil}')\n", name=evil, nickname=evil)], form)
    code, out, _err = cli(path, "--format", fmt, "--show-code")
    assert code == 0
    for bad in ("\x1b", "\u202e", "\x07", "\u2066"):
        assert bad not in out
    if fmt == "json":
        assert "\\u001b" not in out and "\\u202e" not in out
        assert json.loads(out)["files"][0]["code_components"][0]["source"].startswith("#r: pkg")


@pytest.mark.parametrize("form", FORMS)
def test_ten_thousand_code_components(tmp_path, form):
    objs = [code_obj("ghpython", f"#r: p{i}\n", index=i) for i in range(10_000)]
    r = read_scripts(write(tmp_path, objs, form))
    assert r.summary()["code"] == 10_000 and r.summary()["packages"] == 10_000


@pytest.mark.parametrize("form", FORMS)
def test_clusters_nested_beyond_the_limit_are_not_read(tmp_path, form, cli):
    path = write(tmp_path, [in_clusters(code_obj("ghpython"), 17)], form)
    code, out, err = cli(path)
    assert code == 2 and "NOT READ" in out and "Traceback" not in out + err


@pytest.mark.parametrize("form", FORMS)
def test_damaged_cluster_is_not_read_and_not_reported_empty(tmp_path, form, cli):
    path = write(tmp_path, [B.raw_cluster_object(b"\x00garbage")], form)
    code, out, _ = cli(path, "--format", "json")
    doc = json.loads(out)
    assert code == 2 and doc["files"] == [] and "cluster" in doc["errors"][0]["error"]


def test_fuzzed_gh_bytes_raise_only_ghxerror(tmp_path):
    good = W.tree_to_gh(B.definition([code_obj("python3-r8"), in_clusters(code_obj("ghpython"), 2),
                                      plain_obj(TRIGGER, "Trigger", ("Interval", "gh_int32", "10"), index=1)]))
    raw = W.encode_chunk(B.definition([code_obj("csharp-r8"), in_clusters(code_obj("csharp-legacy"), 1)]))
    rng = random.Random(1201)
    path = tmp_path / "f.gh"
    other = 0
    for i in range(1500):
        data = bytearray(good if i % 2 else raw)
        for _ in range(rng.randint(1, 8)):
            data[rng.randrange(len(data))] = rng.randrange(256)
        path.write_bytes(bytes(data) if i % 2 else W.deflate(bytes(data)))
        try:
            read_scripts(path)
        except GhxError:
            pass
        except Exception:   # noqa: BLE001 - this is what the test counts
            other += 1
    assert other == 0


# --- extract -------------------------------------------------------------------------------------

def test_extract_uses_generated_names_and_never_overwrites(tmp_path, cli):
    path = write(tmp_path, [code_obj("python3-r8", nickname="../../evil", instance="../../../x"),
                            code_obj("csharp-legacy", "// c#\n", index=1, instance="ABCDEF12-0000-0000-0000-000000000000")],
                 "ghx")   # .ghx: a GUID item can hold any text there
    out_dir = tmp_path / "out"
    code, _out, err = cli(path, "--extract", out_dir)
    files = sorted(p.name for p in out_dir.iterdir())
    assert code == 0 and "wrote 2" in err
    assert files == ["001-0001-python3-r8-noid.py", "001-0002-csharp-legacy-abcdef12.cs"]
    assert not any(tmp_path.parent.glob("evil*")) and list(tmp_path.glob("**/x")) == []
    first = out_dir / files[0]
    assert first.read_text(encoding="utf-8") == PY_SRC
    assert not os.stat(first).st_mode & (stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    first.write_text("mine", encoding="utf-8")
    code, _out, err = cli(path, "--extract", out_dir)
    assert code == 2 and "nothing is overwritten" in err
    assert first.read_text(encoding="utf-8") == "mine"


# --- CLI and exit codes --------------------------------------------------------------------------

@pytest.mark.parametrize("form", FORMS)
def test_fail_on(tmp_path, form, cli):
    git = code_obj("python3-r8", '#r "pip: git+https://example.org/r.git"\n')
    timer = plain_obj(TRIGGER, "Trigger", ("Interval", "gh_int32", "50"), index=1)
    path = write(tmp_path, [git, timer], form)
    assert cli(path)[0] == 0
    for cond, expected in (("code", 1), ("packages", 1), ("git", 1), ("timer", 1), ("any", 1),
                           ("hops", 0), ("custom-index", 0), ("local-path", 0)):
        assert cli(path, "--fail-on", cond)[0] == expected, cond
    empty = write(tmp_path, [B.obj("Slider", B.GUID_SLIDER)], form, "empty")
    assert cli(empty, "--fail-on", "any")[0] == 0


def test_usage_and_missing_files_exit_2(tmp_path, cli):
    assert cli(tmp_path / "nope.ghx")[0] == 2
    assert cli(tmp_path)[0] == 2                       # folder with no definitions
    assert cli("x.ghx", "--fail-on", "bogus")[0] == 2


def test_json_shape_and_folder_scan(tmp_path, cli):
    (tmp_path / "d").mkdir()
    write(tmp_path / "d", [code_obj("python3-r8")], "gh", "a")
    write(tmp_path / "d", [code_obj("ghpython")], "ghx", "b")
    code, out, _ = cli(tmp_path / "d", "--format", "json")
    doc = json.loads(out)
    assert code == 0 and doc["schema"] == "ghx-scripts/1" and doc["errors"] == []
    assert sorted(f["source_format"] for f in doc["files"]) == ["gh", "ghx"]
    f = doc["files"][0]
    assert set(f) == {"file", "source_format", "warnings", "code_components", "triggers", "hops", "expressions",
                      "clusters", "enabled_state", "summary"}
    assert f["enabled_state"] == "per component" and "source" not in f["code_components"][0]
    assert f["summary"]["packages"] == 1      # pip compas_fab; the venv line is not a package


def test_text_never_says_safe(tmp_path, cli):
    path = write(tmp_path, [B.obj("Slider", B.GUID_SLIDER)], "ghx")
    low = cli(path)[1].replace(str(path), "").lower()
    assert "does not say whether" in low and not any(w in low for w in ("safe", "clean", "malware", "verified"))


# --- opt-in real public samples (downloaded by the user, never committed) ------------------------

SAMPLES = os.environ.get("GHXDEPS_SCRIPT_SAMPLES")


@pytest.mark.skipif(not SAMPLES, reason="set GHXDEPS_SCRIPT_SAMPLES to a folder with the public sample files")
def test_real_public_samples():
    from pathlib import Path
    d = Path(SAMPLES)
    r = read_scripts(d / "00_install.ghx")            # gramaziokohler/workshop_compas_fab_2, MIT
    assert [c.kind for c in r.code] == ["python3-r8"]
    assert [(x.provider, x.spec) for x in r.code[0].directives] == [("pip", "compas_fab>=2"), ("venv", "workshop_fab2")]
    r = read_scripts(d / "02_receive_values.ghx")     # gramaziokohler/workshop_ds_2023, MIT
    assert [c.kind for c in r.code] == ["ghpython"] * 3 and [t["interval_ms"] for t in r.triggers] == [2000]
    assert [c.locked for c in r.code].count(True) == 1                   # one GhPython saved with Locked=true
    assert all(c.locked in (True, None) and c.hidden is None for c in r.code)
    r = read_scripts(d / "alternative_weather.gh")    # ladybug-tools/lbt-grasshopper-samples, AGPL-3.0
    assert any(c.kind == "ghpython" and c.name == "DF Write EPW" for c in r.code)


# --- O-2: saved Locked / Hidden state per code component --------------------------------------

def _with_state(obj, **state):
    """Add Container items Locked/Hidden (gh_bool) as seen on script components in public files."""
    items = obj.find("chunks/chunk[@name='Container']/items")
    for name, text in state.items():
        ET.SubElement(items, "item", name=name, type_name="gh_bool").text = text
    items.set("count", str(len(items)))
    return obj


@pytest.mark.parametrize("form", ["gh", "ghx"])
@pytest.mark.parametrize("kind", ["python3-r8", "ghpython", "csharp-legacy"])
def test_locked_and_hidden_are_read_per_component(tmp_path, form, kind):
    objs = [_with_state(code_obj(kind, index=0), Locked="true", Hidden="true"),
            _with_state(code_obj(kind, index=1, instance="b4631747-c137-4ce9-9a00-000000000002"), Locked="false"),
            code_obj(kind, index=2, instance="b4631747-c137-4ce9-9a00-000000000003")]
    r = read_scripts(write(tmp_path, objs, form))
    assert [(c.locked, c.hidden) for c in r.code] == [(True, True), (False, None), (None, None)]
    d = [c.to_dict() for c in r.code]
    assert [(x["locked"], x["hidden"]) for x in d] == [(True, True), (False, "not read"), ("not read", "not read")]


@pytest.mark.parametrize("form", ["gh", "ghx"])
def test_locked_state_inside_a_cluster_is_read(tmp_path, form):
    r = read_scripts(write(tmp_path, [in_clusters(_with_state(code_obj("ghpython"), Locked="true"), 2)], form))
    assert [(c.cluster_path, c.locked) for c in r.code] == [(["Outer", "Inner"], True)]


def test_state_with_an_unexpected_value_is_not_read(tmp_path):
    obj = _with_state(code_obj("ghpython"), Locked="maybe", Hidden="")
    r = read_scripts(write(tmp_path, [obj], "ghx"))
    assert (r.code[0].locked, r.code[0].hidden) == (None, None)
    assert r.code[0].to_dict()["locked"] == "not read"


def test_state_items_of_parameters_are_not_the_component_state(tmp_path):
    obj = code_obj("ghpython")
    param = B.chunk("param_input", [("Locked", "gh_bool", "true"), ("Hidden", "gh_bool", "true")])
    container = obj.find("chunks/chunk[@name='Container']")
    box = container.find("chunks")
    if box is None:
        box = ET.SubElement(container, "chunks", count="0")
    box.append(param)
    box.set("count", str(len(box)))
    r = read_scripts(write(tmp_path, [obj], "ghx"))
    assert (r.code[0].locked, r.code[0].hidden) == (None, None)


def test_text_and_markdown_show_locked_and_preview_off(tmp_path, cli):
    path = write(tmp_path, [_with_state(code_obj("ghpython"), Locked="true", Hidden="true")], "ghx")
    code, out, _ = cli(path)
    assert code == 0 and "[locked (disabled), preview off]" in out
    assert "Locked/Hidden state is shown only when saved in the file" in out
    code, out, _ = cli(path, "--format", "md")
    assert code == 0 and "| State |" in out and "| locked (disabled), preview off |" in out


# --- ghx-scripts fixes (2026-12-01) ----------------------------------------------------------------

@pytest.mark.parametrize("src,expected", [
    ('# /// script\n# dependencies = ["requests[socks]>=2", "numpy"]\n# ///\n',
     [("pip", "requests[socks]>=2", 2), ("pip", "numpy", 2)]),
    ('# /// script\n# dependencies = [\n#   "requests[socks,http2]==2.32",\n#   \'pandas[excel]\',\n#   "numpy",\n# ]\n# ///\n',
     [("pip", "requests[socks,http2]==2.32", 3), ("pip", "pandas[excel]", 4), ("pip", "numpy", 5)]),
    ('# /// script\n# dependencies = ["a[x]"]\n# requires-python = ">=3.9"\n# ///\n', [("pip", "a[x]", 2)]),
])
def test_pep723_extras_keep_the_whole_dependency_list(src, expected):
    assert [(d.provider, d.spec, d.line) for d in parse_directives(src)] == expected
    assert all("pep723" in d.flags for d in parse_directives(src))


@pytest.mark.parametrize("form", FORMS)
def test_fail_on_packages_sees_pep723_entries_with_extras(tmp_path, form, cli):
    src = '# /// script\n# dependencies = ["requests[socks]>=2", "numpy"]\n# ///\nimport requests\n'
    path = write(tmp_path, [code_obj("python3-r8", src)], form)
    assert cli(path, "--fail-on", "packages")[0] == 1


def test_long_line_inside_a_pep723_block_is_reported():
    src = '# /// script\n# dependencies = [\n#   "numpy",\n#   "' + "x" * 5000 + '",\n#   "scipy",\n# ]\n# ///\n'
    got = [(d.provider, d.flags, d.line) for d in parse_directives(src)]
    assert got == [("pip", ["pep723", "unpinned"], 3), ("unrecognised", ["line_too_long", "pep723"], 4),
                   ("pip", ["pep723", "unpinned"], 5)]
    unterminated = '# /// script\n# dependencies = [\n#   "' + "y" * 5000 + '",\n#   "numpy",\n'
    assert [(d.provider, d.flags, d.line) for d in parse_directives(unterminated)] == [
        ("unrecognised", ["line_too_long", "pep723", "unterminated_block"], 3),
        ("pip", ["pep723", "unpinned", "unterminated_block"], 4)]


def test_a_leading_byte_order_mark_does_not_hide_line_1():
    assert [(d.provider, d.spec, d.line) for d in parse_directives("\ufeff#r: numpy\nimport numpy\n")] == \
        [("pip", "numpy", 1)]
    assert parse_directives("x = 1\n\ufeff#r: numpy\n") == []      # only a BOM at the very start is dropped


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("text", ["QUJD=", "QUJD==", "QQ", "QUI", "QUJDR"])
def test_base64_with_a_bad_length_is_not_read_on_any_python(tmp_path, form, text, cli):
    path = write(tmp_path, [code_obj("python3-r8", raw_text=text)], form)
    with pytest.raises(GhxError, match="not valid base64"):
        read_scripts(path)
    code, out, err = cli(path)
    assert code == 2 and "Traceback" not in out + err


@pytest.mark.parametrize("form", FORMS)
@pytest.mark.parametrize("interval,expected", [
    ("\u00b2", None), ("\u0663", None), ("9" * 5000, None), ("12345678901", None), (" 12 ", 12), ("0", 0),
    ("-5", None), ("1e3", None), ("", None), ("4294967295", 4294967295),
])
def test_trigger_interval_never_crashes(tmp_path, form, interval, expected, cli):
    objs = [plain_obj(TRIGGER, "Trigger", ("Interval", "gh_string", interval), index=0),
            code_obj("ghpython", index=1)]
    path = write(tmp_path, objs, form)
    r = read_scripts(path)
    assert [t["interval_ms"] for t in r.triggers] == [expected]
    code, out, err = cli(path, "--format", "json")
    assert code == 0 and json.loads(out)["files"][0]["triggers"][0]["interval_ms"] == expected


def test_help_says_any_file_and_mentions_extract_and_markdown(cli):
    code, out, _ = cli("--help")
    flat = " ".join(out.split())
    assert code == 0
    assert "exit 1 when any file has this" in flat
    assert "--extract fails" in flat
    assert "not in md" in flat
