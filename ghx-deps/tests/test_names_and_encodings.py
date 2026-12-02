"""Files that used to crash a command instead of being reported, and the message for .ghz.

* A file name that is not valid UTF-8 (possible on Linux) is read; Markdown and text
  show the undecodable bytes as ``?``, JSON keeps them as ``\\udcXX`` escapes.
* An XML declaration naming an unknown or unusable encoding makes the file "not read"
  (exit 2) with a message, in every command, and a folder run still reports the rest.
* ``ghx-groups`` and ``ghx-sliders`` text output is cleaned like the other commands'.
* Commands that don't read ``.ghz`` point to ghx-deps, which does.

All inputs are synthetic.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from ghxdeps import canvas, container
from ghxdeps.cli import main as deps_main
from ghxdeps.diff import main as diff_main
from ghxdeps.groups import GROUP_TYPE, main as groups_main
from ghxdeps.manifest import GhxError, read_manifest
from ghxdeps.safetext import json_text, sanitize
from ghxdeps.scripts import main as scripts_main, read_scripts
from ghxdeps.sliders import main as sliders_main

import make_fixtures as mf

SRC = str(Path(__file__).resolve().parents[1] / "src")
CONTROL = [chr(c) for c in range(0x20) if c != 0x0a] + ["\x7f"] + [chr(c) for c in range(0x80, 0xA0)] + \
    ["\u061c", "\u200e", "\u200f", "\u2028", "\u2029"] + [chr(c) for c in range(0x202A, 0x202F)] + \
    [chr(c) for c in range(0x2066, 0x206A)]


def call(fn, *args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


def call_argv(fn, monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["prog", *map(str, args)])
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = fn()
    return code, out.getvalue(), err.getvalue()


def entry(module: str, *args, output_encoding="utf-8"):
    """Run a console entry point in a child process with strict UTF-8 standard streams."""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([SRC, os.environ.get("PYTHONPATH", "")]),
               PYTHONIOENCODING=output_encoding)
    code = f"import sys; from ghxdeps.{module} import entry; sys.argv[0] = 'x'; entry()"
    return subprocess.run([sys.executable, "-c", code, *map(str, args)], capture_output=True, env=env)


def clean(text: str) -> bool:
    return not any(c in text for c in CONTROL)


# --- file names that are not valid UTF-8 -------------------------------------------------------

@pytest.fixture()
def undecodable(tmp_path):
    if os.name == "nt" or sys.getfilesystemencoding().lower() not in ("utf-8", "utf8"):
        pytest.skip("needs a POSIX file system with UTF-8 file names")
    raw = os.fsencode(str(tmp_path)) + b"/bad\xff\xfe.ghx"
    try:
        with open(raw, "wb") as fh:
            fh.write(mf.ghx([("MeshKit", "1.0", "1.0.0.0", "Ann", "aaaaaaaa-1111-4000-8000-000000000001")],
                            [mf.SLIDER]).encode())
    except OSError:
        pytest.skip("this file system rejects file names that are not valid UTF-8")
    return os.fsdecode(raw)


@pytest.mark.parametrize("extra", [[], ["--format", "json"]], ids=["md", "json"])
def test_undecodable_file_name_is_read(undecodable, extra):
    p = entry("cli", undecodable, *extra)
    assert p.returncode == 0, p.stderr
    assert b"Traceback" not in p.stderr
    out = p.stdout.decode("utf-8")              # strict: the output is valid UTF-8
    if extra:
        doc = json.loads(out)
        assert doc["files"][0]["path"] == undecodable      # exact value, as \udcXX escapes
        assert "\\udcff\\udcfe" in out
    else:
        assert "bad??.ghx" in out and "MeshKit" in out


def test_undecodable_file_name_with_output_file(undecodable, tmp_path):
    report = tmp_path / "r.md"
    p = entry("cli", undecodable, "--output", report, output_encoding="ascii")
    assert p.returncode == 0 and b"Traceback" not in p.stderr
    assert "bad??.ghx" in report.read_text(encoding="utf-8")


@pytest.mark.parametrize("fmt", ["text", "md", "json"])
def test_undecodable_file_name_ghx_scripts(undecodable, fmt):
    p = entry("scripts", undecodable, "--format", fmt)
    assert p.returncode == 0 and b"Traceback" not in p.stderr
    p.stdout.decode("utf-8")


def test_undecodable_file_name_in_an_error_message(tmp_path):
    missing = os.fsdecode(os.fsencode(str(tmp_path)) + b"/gone\xff.ghx")
    p = entry("cli", missing)
    assert p.returncode == 2 and b"Traceback" not in p.stderr


def test_surrogates_are_replaced_in_text_and_escaped_in_json():
    assert sanitize("a\udcffb") == "a?b"
    assert json_text('"a\udcffb"') == '"a\\udcffb"'
    assert json.loads(json_text(json.dumps("a\udcffb", ensure_ascii=False))) == "a\udcffb"
    assert json_text("plain \u4e2d") == "plain \u4e2d"


# --- unknown or unusable XML encodings ----------------------------------------------------------

ENCODINGS = ["utfe8", "bogus-x", "rot13", "hex", "utf-7", "idna", "punycode", "base64"]


def enc_file(tmp_path, enc, name="e.ghx"):
    p = tmp_path / name
    p.write_bytes(f'<?xml version="1.0" encoding="{enc}"?>\n<Archive name="Root"/>\n'.encode())
    return p


@pytest.mark.parametrize("enc", ENCODINGS)
def test_unknown_xml_encoding_is_not_read(tmp_path, enc):
    code, out, err = call(deps_main, enc_file(tmp_path, enc))
    assert code == 2
    assert "Not read" in out and "declares an XML encoding that cannot be read" in out
    assert "Traceback" not in out + err
    with pytest.raises(GhxError, match="XML encoding"):
        read_manifest(enc_file(tmp_path, enc))


def test_unknown_xml_encoding_json_error_entry(tmp_path):
    code, out, _ = call(deps_main, enc_file(tmp_path, "utfe8"), "--format", "json")
    assert code == 2
    (err,) = json.loads(out)["errors"]
    assert "XML encoding" in err["message"]


def test_unknown_xml_encoding_does_not_hide_the_other_files(tmp_path):
    (tmp_path / "a.ghx").write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    enc_file(tmp_path, "utfe8", "b.ghx")
    code, out, _ = call(deps_main, tmp_path)
    assert code == 2 and out.startswith("1 definition(s) read, 1 not read.")


@pytest.mark.parametrize("fn", [groups_main, sliders_main, scripts_main], ids=["groups", "sliders", "scripts"])
def test_unknown_xml_encoding_in_the_other_commands(tmp_path, fn):
    code, out, err = call(fn, enc_file(tmp_path, "rot13"))   # ghx-scripts reports it on stdout, like ghx-deps
    assert code == 2 and "XML encoding" in out + err and "Traceback" not in out + err


@pytest.mark.parametrize("fn", [canvas.notes_cli, canvas.wires_cli], ids=["notes", "wires"])
def test_unknown_xml_encoding_in_notes_and_wires(tmp_path, fn, monkeypatch):
    code, _, err = call_argv(fn, monkeypatch, enc_file(tmp_path, "hex"))
    assert code == 2 and "XML encoding" in err


def test_unknown_xml_encoding_in_ghx_deps_diff(tmp_path):
    good = tmp_path / "g.ghx"
    good.write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    code, _, err = call(diff_main, good, enc_file(tmp_path, "utfe8"))
    assert code == 2 and "XML encoding" in err


def test_unknown_xml_encoding_in_ghx_scripts_folder_run(tmp_path):
    with pytest.raises(GhxError, match="XML encoding"):
        read_scripts(enc_file(tmp_path, "idna"))


# --- ghx-groups / ghx-sliders text output ------------------------------------------------------

EVIL = "N&#x9b;31m&#x202e;X&#10;FAKE [deadbeef] = 1 (range 0 to 1)&#x2066;&#x2028;"


def group_file(tmp_path):
    txt = mf.ghx([], [("Group", GROUP_TYPE), mf.BOX]).replace(
        'type_code="9">00000000-0000-4000-8000-000000000000</item>',
        'type_code="9">00000000-0000-4000-8000-000000000000</item>'
        f'<item name="NickName" type_name="gh_string" type_code="10">{EVIL}</item>'
        '<item name="ID" type_name="gh_guid" type_code="9">00000000-0000-4000-8000-000000000001</item>', 1)
    assert EVIL in txt
    p = tmp_path / "g.ghx"
    p.write_text(txt, encoding="utf-8")
    return p


def slider_file(tmp_path):
    src = Path(__file__).resolve().parent / "data" / "number_sliders.ghx"
    text = src.read_text(encoding="utf-8")
    assert ">Width<" in text
    p = tmp_path / "s.ghx"
    p.write_text(text.replace(">Width<", ">" + EVIL + "<"), encoding="utf-8")
    return p


def test_ghx_groups_text_is_cleaned(tmp_path):
    code, out, _ = call(groups_main, group_file(tmp_path))
    assert code == 0 and clean(out)
    assert out.count("\n") == 2 and "N?31m?X?FAKE" in out


def test_ghx_sliders_text_is_cleaned(tmp_path):
    code, out, _ = call(sliders_main, slider_file(tmp_path))
    assert code == 0 and clean(out)
    assert "N?31m?X?FAKE" in out and not any(line.startswith("FAKE") for line in out.splitlines())


def test_ghx_groups_and_sliders_json_keep_exact_values(tmp_path):
    for fn, p in ((groups_main, group_file(tmp_path)), (sliders_main, slider_file(tmp_path))):
        code, out, _ = call(fn, p, "--json")
        assert code == 0 and "\\u202e" in out and "\\u009b" in out


@pytest.mark.parametrize("ch", ["\u061c", "\u2028", "\u2029"])
def test_sanitize_replaces_arabic_letter_mark_and_line_separators(ch):
    assert sanitize(f"a{ch}b") == "a?b"
    assert sanitize(f"a{ch}b", multiline=True) == "a?b"


# --- base64 padding is judged the same on every Python ----------------------------------------

@pytest.mark.parametrize("form", ["gh", "ghx"])
@pytest.mark.parametrize("text", ["QUJD====", "YWJj====", "QU==JD", "Q===", "=QUJ"])
def test_excess_or_misplaced_base64_padding_is_not_read(tmp_path, form, text):
    from test_scripts import code_obj, write
    with pytest.raises(GhxError, match="not valid base64"):
        read_scripts(write(tmp_path, [code_obj("python3-r8", raw_text=text)], form))


@pytest.mark.parametrize("form", ["gh", "ghx"])
@pytest.mark.parametrize("text", ["QUJD", "QUI=", "QQ=="])
def test_valid_base64_padding_is_still_read(tmp_path, form, text):
    from test_scripts import code_obj, write
    read_scripts(write(tmp_path, [code_obj("python3-r8", raw_text=text)], form))


# --- .ghz given to a command that does not read it ----------------------------------------------

def ghz(path):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("Document.root", b"synthetic")
        zf.writestr("Requirements.root", b"\x00synthetic")
    return path


def assert_points_to_ghx_deps(err):
    assert "does not read .ghz" in err and "run ghx-deps on it" in err
    assert ".ghx only" not in err and "did not parse the requirements" not in err


@pytest.mark.parametrize("fn", [groups_main, sliders_main, scripts_main], ids=["groups", "sliders", "scripts"])
def test_other_commands_point_to_ghx_deps_for_ghz(tmp_path, fn):
    code, out, err = call(fn, ghz(tmp_path / "t.ghz"))
    assert code == 2
    assert_points_to_ghx_deps(out + err)


@pytest.mark.parametrize("fn", [canvas.notes_cli, canvas.wires_cli], ids=["notes", "wires"])
def test_notes_and_wires_point_to_ghx_deps_for_ghz(tmp_path, fn, monkeypatch):
    code, _, err = call_argv(fn, monkeypatch, ghz(tmp_path / "t.ghz"))
    assert code == 2
    assert_points_to_ghx_deps(err)


def test_damaged_ghz_message_does_not_say_ghx_only(tmp_path):
    p = tmp_path / "broken.ghz"
    p.write_bytes(b"PK\x03\x04 truncated")
    for fn in (deps_main, groups_main):
        code, out, err = call(fn, p)
        assert code == 2 and ".ghx only" not in out + err and "Nothing was read" in out + err


def test_ghz_with_too_many_entries_keeps_the_ghx_deps_wording(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "MAX_ENTRIES", 1)
    with pytest.raises(GhxError) as ei:
        read_manifest(ghz(tmp_path / "many.ghz"))
    msg = str(ei.value)
    assert "more entries than ghx-deps counts (1)" in msg and "did not parse the requirements" in msg
    assert ".ghx only" not in msg


def test_ghx_deps_help_mentions_ghz(capsys):
    try:
        deps_main(["--help"])
    except SystemExit:
        pass
    out = " ".join(capsys.readouterr().out.split())
    assert ".ghx, .gh or .ghz file" in out and "or the plug-in requirements of a Grasshopper 2 .ghz, without Rhino." in out
