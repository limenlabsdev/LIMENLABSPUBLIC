import json

import pytest

from conftest import DATA
from size3dm.cli import main

F = str(DATA / "mixed_v80.3dm")


def run(capsys, *argv):
    rc = main(list(argv))
    out = capsys.readouterr()
    return rc, out.out, out.err


def test_text_report(capsys):
    rc, out, err = run(capsys, F)
    assert rc == 0 and err == ""
    assert "mixed_v80.3dm" in out
    assert "archive version 80" in out
    for word in ("object", "user", "Largest objects", "Render Development Kit", "% of file"):
        assert word in out
    assert "bytes as stored" in out


def test_markdown_report(capsys):
    rc, out, _ = run(capsys, F, "--format", "markdown")
    assert rc == 0
    assert out.startswith("# 3dm-size: ")
    assert "| Section | Bytes |" in out


def test_json_report(capsys):
    rc, out, _ = run(capsys, F, "--format", "json", "--top", "2")
    assert rc == 0
    data = json.loads(out)
    assert data["schema"] == "3dm-size/1" and len(data["objects"]["top"]) == 2


def test_top_option_validated(capsys):
    rc, out, err = run(capsys, F, "--top", "-1")
    assert rc == 2 and out == "" and "--top" in err


def test_missing_file(capsys):
    rc, out, err = run(capsys, "/nonexistent/none.3dm")
    assert rc == 2 and out == "" and "none.3dm" in err and "Traceback" not in err


def test_help_wording(capsys):
    with pytest.raises(SystemExit) as e:
        main(["--help"])
    assert e.value.code == 0
    text = capsys.readouterr().out.lower()
    for banned in ("corrupt", "safe", "recommend", "bloat", "will break"):
        assert banned not in text
    assert "rhino" in text and "does not open" in text


def test_reports_make_no_causal_claims(capsys):
    for fmt in ("text", "markdown", "json"):
        _, out, _ = run(capsys, F, "--format", fmt)
        for banned in ("corrupt", "safe to", "recommend", "bloat", "can be removed", "unused"):
            assert banned not in out.lower()


def test_control_characters_in_file_name_are_not_echoed(tmp_path, capsys):
    p = tmp_path / "evil\x1b[31mname.3dm"
    p.write_bytes((DATA / "mixed_v80.3dm").read_bytes())
    for fmt in ("text", "markdown"):
        _, out, _ = run(capsys, str(p), "--format", fmt)
        assert "\x1b" not in out
