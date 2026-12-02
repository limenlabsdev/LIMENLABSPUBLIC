"""Markdown and terminal output must not be steerable by text stored in a definition.

Library names, versions, authors, ids, component names, file references, warnings and paths come from
untrusted files. In Markdown they must not add table columns or headings, and no output written for a
terminal may carry ANSI escapes, control characters or bidi overrides. JSON keeps the exact values.
"""

import json
import re
import xml.etree.ElementTree as ET

import ghbin_writer as W
from ghxdeps.diff import main as diff_main
from ghxdeps.safetext import md_cell, md_code, sanitize
from make_fixtures import BOX, PANEL_WITH_PATH, SLIDER, ghx

ESC_NAME = "Evil\x1b[2JKit\u202e\nIn\rjected | col"
UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
BAD = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
PIPE_LIB = ("Mesh|Kit", "2|1", "2.1.0.0", "A | B", "bbbbbbbb-0000-4000-8000-000000000001")


def _hostile_gh(tmp_path, name="hostile.gh", path_text=None, version="1.0"):
    """A binary .gh (which, unlike XML, can hold any character) with a hostile library name."""
    lib = ("PLACEHOLDER", "PLACEHOLDER_VERSION", "1.0.0.0", "PLACEHOLDER_AUTHOR", "bbbbbbbb-0000-4000-8000-000000000009")
    objects = [SLIDER, BOX]
    if path_text is not None:
        objects.append(("Read File", PANEL_WITH_PATH[1], (("Path", "PLACEHOLDER_PATH"),)))
    root = ET.fromstring(ghx([lib], objects))
    for el in root.iter("item"):
        if el.text == "PLACEHOLDER":
            el.text = ESC_NAME
        elif el.text == "PLACEHOLDER_AUTHOR":
            el.text = "Au\x1b[31mthor\u2066"
        elif el.text == "PLACEHOLDER_VERSION":
            el.text = version
        elif el.text == "PLACEHOLDER_PATH":
            el.text = path_text
        elif el.text and "PLACEHOLDER, Version" in el.text:
            el.text = el.text.replace("PLACEHOLDER", "Evil\x1bAsm")
    out = tmp_path / name
    out.write_bytes(W.tree_to_gh(root))
    return out


def _table_rows(md, header_start):
    lines = md.splitlines()
    i = next(n for n, line in enumerate(lines) if line.startswith(header_start))
    rows = []
    for line in lines[i + 2:]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


def test_helpers():
    assert sanitize("a\x1b[31mb\u202ec\nd") == "a?b?c?d"
    assert md_cell("a|b\\c`d\x1b") == "a\\|b\\\\c\\`d?"
    assert md_code(r"C:\Projects\a.csv") == r"`C:\Projects\a.csv`"
    assert md_code("a`b") == "``a`b``"
    assert md_code("`x") == "`` `x ``"
    assert md_code("a\nb") == "`a?b`"


def test_pipes_in_ghx_names_do_not_add_columns(tmp_path, run):
    f = tmp_path / "pipes.ghx"
    f.write_text(ghx([PIPE_LIB], [SLIDER]))
    code, out, _ = run(f)
    assert code == 0
    (all_row,) = _table_rows(out, "| Library | Version | Used by |")
    assert len(UNESCAPED_PIPE.findall(all_row)) == 4
    assert "Mesh\\|Kit" in all_row and "2\\|1" in all_row
    (file_row,) = _table_rows(out, "| Library | Version | Author | Id |")
    assert len(UNESCAPED_PIPE.findall(file_row)) == 5
    assert "A \\| B" in file_row


def test_control_characters_never_reach_markdown(tmp_path, run):
    f = _hostile_gh(tmp_path, path_text="C:\\x\\a`b\u202e## Injected heading\x1b[0m\x9b.csv")
    code, out, err = run(f)
    assert code == 0
    assert not BAD.search(out) and not BAD.search(err)
    assert not any(line.startswith("## Injected") or line.startswith("In") for line in out.splitlines())
    (file_row,) = _table_rows(out, "| Library | Version | Author | Id |")
    assert len(UNESCAPED_PIPE.findall(file_row)) == 5
    assert "| Evil?[2JKit??In?jected \\| col |" in file_row
    assert "Au?[31mthor?" in file_row
    refs = [line for line in out.splitlines() if line.startswith("- `")]
    assert refs == ["- ``C:\\x\\a`b?## Injected heading?[0m?.csv``"]


def test_json_keeps_exact_values(tmp_path, run):
    f = _hostile_gh(tmp_path)
    code, out, _ = run(f, "--format", "json")
    assert code == 0
    (lib,) = json.loads(out)["files"][0]["libraries"]
    # The binary reader already turns C0 controls other than tab/CR/LF into "?" (as XML would refuse them);
    # newlines and bidi overrides survive the reader and are kept as they are in JSON.
    assert "\u202e" in lib["name"] and "\n" in lib["name"] and lib["name"].startswith("Evil?[2JKit")
    assert lib["author"] == "Au?[31mthor\u2066"


def test_readiness_and_allowlist_lines_are_sanitised(tmp_path, run):
    f = _hostile_gh(tmp_path)
    inst = tmp_path / "installed.txt"
    inst.write_text("SomethingElse\n")
    code, out, err = run(f, "--installed", inst, "--allow", "OtherLib")
    assert code == 1
    assert not BAD.search(out) and not BAD.search(err)
    rows = _table_rows(out, "| Library | Id | Yak package |")
    assert len(rows) == 1 and len(UNESCAPED_PIPE.findall(rows[0])) == 10
    assert any(line.startswith("Not in the installed list: Evil?") for line in out.splitlines())
    assert any(line.startswith("Not on the allowlist: Evil?") for line in out.splitlines())


def test_hostile_file_name_in_heading(tmp_path, run):
    f = tmp_path / "a\x1b[31m\u202eb.ghx"
    f.write_text(ghx([], [SLIDER]))
    code, out, _ = run(f)
    assert code == 0
    assert not BAD.search(out)
    assert any(line.startswith("## ") and line.endswith("a??b.ghx") for line in out.splitlines())


def test_diff_text_output_is_sanitised(tmp_path, capsys):
    before = _hostile_gh(tmp_path, "before.gh", version="1.0")
    after = _hostile_gh(tmp_path, "after.gh", version="2.0\x1b[31m\u202e")
    assert diff_main([str(before), str(after)]) == 0
    cap = capsys.readouterr()
    assert cap.out.strip()
    assert not BAD.search(cap.out) and not BAD.search(cap.err)
    assert diff_main([str(before), str(after), "--json"]) == 0
    changes = json.loads(capsys.readouterr().out)
    assert any(c.get("version") == "2.0?[31m\u202e" for c in changes)


def test_c1_csi_bidi_and_newline_from_ghx(tmp_path, run):
    """XML 1.0 allows C1 controls such as U+009B (CSI), bidi overrides and escaped newlines."""
    lib = ("Kit&#x9b;31m&#x202e;&#10;## Not a heading", "1.0", "1.0.0.0", "x", "bbbbbbbb-0000-4000-8000-000000000008")
    text = ghx([("PLACEHOLDER", *lib[1:])], [SLIDER]).replace(">PLACEHOLDER<", ">" + lib[0] + "<")
    f = tmp_path / "c1.ghx"
    f.write_text(text, encoding="utf-8")
    code, out, _ = run(f)
    assert code == 0
    assert not BAD.search(out)
    assert not any(line.startswith("## Not a heading") for line in out.splitlines())
    (file_row,) = _table_rows(out, "| Library | Version | Author | Id |")
    assert file_row.startswith("| Kit?31m??## Not a heading |")
