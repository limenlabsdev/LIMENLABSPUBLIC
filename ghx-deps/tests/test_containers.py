"""Containers ghx-deps does not parse (.ghz zip, zip renamed .ghx) are named and described.

Every archive here is built in the test with invented entry names and bytes;
none is a real Grasshopper 2 file.
"""

from __future__ import annotations

import json
import zipfile

import pytest

from ghxdeps import diff, groups
from ghxdeps.container import MAX_LISTED, describe_zip, is_zip
from ghxdeps.manifest import GhxError, discover, read_manifest

import make_fixtures as mf


def make_zip(path, entries):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return path


GH2_LIKE = {"Document.root": b"\x01\x02synthetic", "Requirements.root": b"\x00\xffsynthetic",
            "Thumbnail.png": b"not a real png", "Fonts/": b""}


@pytest.fixture()
def folder(tmp_path):
    (tmp_path / "a.ghx").write_text(mf.FIXTURES["two_plugins.ghx"](), encoding="utf-8")
    make_zip(tmp_path / "b.ghz", GH2_LIKE)
    return tmp_path


def test_ghz_is_described_not_parsed(tmp_path):
    p = make_zip(tmp_path / "tower.ghz", GH2_LIKE)
    with pytest.raises(GhxError) as ei:
        read_manifest(p)
    msg = str(ei.value)
    assert "Grasshopper 2 .ghz" in msg and "Requirements.root" in msg
    assert "did not parse the requirements" in msg and "no plug-in dependencies were read" in msg
    info = ei.value.detail["container"]
    assert info == {"format": "zip", "entry_count": 3, "entry_count_capped": False,
                    "entries": ["Document.root", "Requirements.root", "Thumbnail.png"],
                    "entries_truncated": False, "requirements_entry": "Requirements.root",
                    "requirements_parsed": False}


def test_ghz_requirements_entry_found_in_subfolder_any_case(tmp_path):
    p = make_zip(tmp_path / "x.ghz", {"doc/REQUIREMENTS.ROOT": b"\x00"})
    assert describe_zip(p)["requirements_entry"] == "doc/REQUIREMENTS.ROOT"


def test_ghz_without_requirements_entry_says_so(tmp_path):
    p = make_zip(tmp_path / "x.ghz", {"readme.txt": b"hi"})
    with pytest.raises(GhxError, match="no Requirements.root entry") as ei:
        read_manifest(p)
    assert "1 entry and" in str(ei.value)
    assert ei.value.detail["container"]["requirements_entry"] is None


def test_ghz_that_is_not_a_zip(tmp_path):
    p = tmp_path / "broken.ghz"
    p.write_bytes(b"PK\x03\x04truncated")
    with pytest.raises(GhxError, match="not a readable zip archive"):
        read_manifest(p)
    p.write_text("<Archive/>", encoding="utf-8")
    with pytest.raises(GhxError, match="not a readable zip archive"):
        read_manifest(p)


def test_missing_ghz(tmp_path):
    with pytest.raises(GhxError, match="does not exist"):
        read_manifest(tmp_path / "nope.ghz")


def test_zip_renamed_to_ghx_is_recognised(tmp_path):
    p = make_zip(tmp_path / "renamed.ghx", GH2_LIKE)
    assert is_zip(p)
    with pytest.raises(GhxError, match=r"zip archive, not XML \(it may be a renamed Grasshopper 2 .ghz\)"):
        read_manifest(p)


def test_entry_list_is_capped_and_names_cleaned(tmp_path):
    entries = {f"part{i:04d}.bin": b"" for i in range(MAX_LISTED + 5)}
    entries["evil\x1b[31m.txt"] = b""
    info = describe_zip(make_zip(tmp_path / "many.ghz", entries))
    assert info["entry_count"] == MAX_LISTED + 6
    assert len(info["entries"]) == MAX_LISTED and info["entries_truncated"] is True
    info = describe_zip(make_zip(tmp_path / "evil.ghz", {"evil\x1b[31m.txt": b""}))
    assert info["entries"] == ["evil?[31m.txt"]


def test_nothing_is_extracted(tmp_path, monkeypatch):
    p = make_zip(tmp_path / "x.ghz", GH2_LIKE)
    monkeypatch.setattr(zipfile.ZipFile, "open", lambda *a, **k: pytest.fail("entry was opened"))
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda *a, **k: pytest.fail("entry was read"))
    assert describe_zip(p)["entry_count"] == 3


def test_ordinary_ghx_is_not_a_zip(fx):
    assert not is_zip(fx["two_plugins.ghx"]) and not is_zip(fx["not_xml.ghx"])
    assert not is_zip(fx["core_only.ghx"].parent / "does-not-exist.ghx")


# --- folder scans and CLI --------------------------------------------------------------------

def test_folder_scan_reports_ghz_instead_of_skipping_it(folder):
    ghx, gh = discover([folder])
    assert [p.name for p in ghx] == ["a.ghx", "b.ghz"] and gh == []


def test_cli_markdown_lists_ghz_as_not_read_exit_2(folder, run):
    code, out, _ = run(folder)
    assert code == 2
    assert out.startswith("1 definition(s) read, 1 not read.")
    assert "## " + str(folder / "b.ghz") in out
    assert "Not read: '" in out and "did not parse the requirements" in out
    assert "MeshKit" in out  # the readable file is still reported


def test_cli_json_error_carries_container_facts(folder, run):
    code, out, _ = run(folder, "--format", "json")
    assert code == 2
    doc = json.loads(out)
    assert len(doc["files"]) == 1
    (err,) = doc["errors"]
    assert err["path"].endswith("b.ghz")
    assert err["container"]["requirements_entry"] == "Requirements.root"
    assert err["container"]["requirements_parsed"] is False
    assert "schema_version" not in doc  # unchanged rule: only with readiness


def test_cli_json_errors_without_container_keep_their_shape(fx, run):
    _, out, _ = run(fx["binary.gh"], fx["not_xml.ghx"], "--format", "json")
    assert all(set(e) == {"path", "message"} for e in json.loads(out)["errors"])


def test_installed_check_cannot_pass_silently_on_ghz(folder, run, tmp_path):
    inst = tmp_path / "installed.txt"
    inst.write_text("MeshKit\nSolarLab\n", encoding="utf-8")
    code, _, _ = run(folder, "--installed", inst, "--fail-on", "missing")
    assert code == 2  # without the .ghz it would be 0


def test_diff_and_groups_give_the_same_reason(folder, capsys):
    assert diff.main([str(folder / "a.ghx"), str(folder / "b.ghz")]) == 2
    assert "did not parse the requirements" in capsys.readouterr().err
    assert groups.main([str(folder / "b.ghz")]) == 2
    assert "Grasshopper 2 .ghz" in capsys.readouterr().err
