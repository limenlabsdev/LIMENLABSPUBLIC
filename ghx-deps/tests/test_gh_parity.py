"""ghx-deps and ghx-deps-diff on binary .gh: same answers as for .ghx, exit codes, report shape.

The opt-in test at the end reads real .gh/.ghx pairs from a local folder named
by GHXDEPS_GH_SAMPLES (skipped by default; no third-party file is shipped).
"""

import json
import os
import zipfile
from pathlib import Path

import pytest

import ghbin_writer as W
from ghxdeps import diff, groups, read_manifest, sliders


@pytest.fixture()
def mixed(fx, tmp_path):
    d = tmp_path / "mixed"
    d.mkdir()
    (d / "a.ghx").write_bytes(fx["two_plugins.ghx"].read_bytes())
    W.ghx_to_gh(fx["scripts_clusters_paths.ghx"], d / "b.gh")
    with zipfile.ZipFile(d / "c.ghz", "w") as z:
        z.writestr("Requirements.root", b"\x00")
    (d / "d.gh").write_bytes(W.deflate(b"\x04Root\xff\xff\xff\xff")[:-1])
    return d


def test_mixed_folder_reports_readable_files_and_exits_2(mixed, run):
    code, out, err = run(mixed, "--format", "json")
    assert code == 2 and "Traceback" not in err
    doc = json.loads(out)
    assert sorted(Path(f["path"]).name for f in doc["files"]) == ["a.ghx", "b.gh"]
    assert sorted(Path(e["path"]).name for e in doc["errors"]) == ["c.ghz", "d.gh"]


def test_json_has_additive_keys(fx, tmp_path, run):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    code, out, _ = run(gh, fx["two_plugins.ghx"], "--format", "json")
    assert code == 0
    by_name = {Path(f["path"]).name: f for f in json.loads(out)["files"]}
    g, x = by_name["two.gh"], by_name["two_plugins.ghx"]
    assert g["source_format"] == "gh" and x["source_format"] == "ghx"
    assert g["warnings"] == [] and x["warnings"] == []
    assert g["reader"] == {"name": "ghio-binary", "version": 1, "best_effort": True}
    assert "reader" not in x
    for key in ("libraries", "object_count", "components", "script_components", "clusters", "file_references"):
        assert g[key] == x[key], key
    assert set(x) - {"source_format", "warnings", "cluster_scan"} == {
        "path", "grasshopper_version", "archive_version", "libraries", "not_allowed", "object_count",
        "components", "script_components", "clusters", "file_references"}


def test_markdown_marks_binary_files(fx, tmp_path, run):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    code, out, _ = run(gh)
    assert code == 0
    assert f"## {gh} (binary .gh, best-effort reader)" in out
    assert "MeshKit" in out and "SolarLab" in out


def test_markdown_lists_warnings(fx, tmp_path, run):
    p = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "renamed.ghx")
    _, out, _ = run(p)
    assert "Warning: " in out and "binary .gh archive, not XML" in out


def test_allowlist_hit_on_gh_exits_1(fx, tmp_path, run):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    assert run(gh, "--allow", "MeshKit")[0] == 1
    assert run(gh, "--allow", "MeshKit", "--allow", "SolarLab")[0] == 0


def test_installed_check_on_gh(fx, tmp_path, run):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    inst = tmp_path / "installed.txt"
    inst.write_text("MeshKit\n", encoding="utf-8")
    assert run(gh, "--installed", inst, "--fail-on", "missing")[0] == 1
    inst.write_text("MeshKit\nSolarLab\n", encoding="utf-8")
    assert run(gh, "--installed", inst, "--fail-on", "missing")[0] == 0


def test_diff_gh_against_ghx(fx, tmp_path, capsys):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    assert diff.main([str(gh), str(fx["two_plugins.ghx"]), "--check"]) == 0
    assert "No dependency changes." in capsys.readouterr().out
    other = W.ghx_to_gh(fx["core_only.ghx"], tmp_path / "core.gh")
    assert diff.main([str(other), str(gh), "--json", "--check"]) == 1
    changes = json.loads(capsys.readouterr().out)
    assert {c["name"] for c in changes if c["kind"] == "library"} == {"MeshKit", "SolarLab"}


def test_diff_unreadable_gh_exits_2(tmp_path, fx, capsys):
    bad = tmp_path / "bad.gh"
    bad.write_bytes(b"\x00\x01\x02garbage")
    assert diff.main([str(bad), str(fx["two_plugins.ghx"])]) == 2
    assert "could not be read as a binary .gh file" in capsys.readouterr().err


def test_canvas_tools_still_reject_gh(fx, tmp_path, capsys):
    gh = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "two.gh")
    assert groups.main([str(gh), "--json"]) == 2
    assert sliders.main([str(gh)]) == 2
    assert "binary .gh" in capsys.readouterr().err


SAMPLES = os.environ.get("GHXDEPS_GH_SAMPLES")


@pytest.mark.skipif(not SAMPLES, reason="set GHXDEPS_GH_SAMPLES to a folder of real .gh files (opt-in)")
def test_real_samples():
    folder = Path(SAMPLES)
    files = sorted(folder.glob("*.gh"))
    assert files, f"no .gh files in {folder}"
    for gh in files:
        m = read_manifest(gh)
        assert m.source_format == "gh", gh
        ghx = gh.with_suffix(".ghx")
        if ghx.exists():
            a, b = read_manifest(ghx), m
            for key in ("grasshopper_version", "archive_version", "libraries", "components",
                        "script_components", "clusters", "file_references"):
                assert getattr(a, key) == getattr(b, key), (gh.name, key)
