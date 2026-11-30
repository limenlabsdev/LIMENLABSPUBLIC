"""3dm-handover: inventory and published-limit flags. Synthetic files only."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import rhino3dm as r

from inspect3dm.handover import (
    MAX_DISTANCE_FROM_ORIGIN_MM,
    MAX_TOTAL_EXTENT_MM,
    COMMAND,
    inspect_path,
    main,
    render_text,
)
from make_fixtures import box_brep, closed_tetra_mesh, open_triangle_mesh, write_model


def _units(model, system):
    model.Settings.ModelUnitSystem = system


def _can_set_units() -> bool:
    try:
        m = r.File3dm()
        m.Settings.ModelUnitSystem = r.UnitSystem.Meters
        return True
    except AttributeError:
        return False


NEEDS_UNITS = pytest.mark.skipif(
    not _can_set_units(),
    reason="this rhino3dm cannot set ModelUnitSystem; build fixtures under rhino3dm 8",
)


def _model(units=r.UnitSystem.Millimeters, tol=0.001, angle=1.0):
    m = r.File3dm()
    _units(m, units)
    m.Settings.ModelAbsoluteTolerance = tol
    if hasattr(m.Settings, "ModelAngleToleranceDegrees"):
        m.Settings.ModelAngleToleranceDegrees = angle
    return m


def _attrs():
    a = r.ObjectAttributes()
    a.Name = "obj"
    return a


def _write(tmp_path, model, name="model.3dm"):
    path = tmp_path / name
    assert write_model(model, path)
    return path


def _run(capsys, args):
    code = main([str(a) for a in args])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@NEEDS_UNITS
def test_closed_box_near_origin_is_clean(tmp_path, capsys):
    m = _model(tol=0.1)
    m.Objects.AddBrep(box_brep(r.BoundingBox(0, 0, 0, 10, 10, 10)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["tool"] == COMMAND
    assert report["schema_version"] == "1.0"
    assert report["document"]["units"] == "millimeters"
    assert report["document"]["absolute_tolerance"] == pytest.approx(0.1)
    assert report["document"]["recommended_absolute_tolerance"] == pytest.approx(0.1)
    types = report["inventory"]["by_type"]
    assert types["Brep"] == {"count": 1, "closed": 1, "open": 0, "unclassified": 0}
    assert report["inventory"]["model_objects"] == 1
    assert report["inventory"]["block_definition_objects"] == 0
    assert report["flags"] == []
    ext = report["extents"]
    assert ext["bbox_min"] == [0.0, 0.0, 0.0]
    assert ext["bbox_max"] == [10.0, 10.0, 10.0]
    assert ext["max_distance_from_origin"] == pytest.approx(math.sqrt(300.0))
    code, out, err = _run(capsys, [path])
    assert code == 0 and err == ""
    assert "Flags: none." in out
    assert "Brep: 1 (1 closed, 0 open)" in out
    assert "does not run Rhino or Revit" in out


@NEEDS_UNITS
def test_open_brep_and_uncapped_extrusion_are_info_only(tmp_path, capsys):
    m = _model(tol=0.1)
    ruled = r.NurbsSurface.CreateRuledSurface(
        r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(10, 0, 0)),
        r.LineCurve(r.Point3d(0, 10, 0), r.Point3d(10, 10, 0)),
    )
    m.Objects.AddBrep(r.Brep.CreateFromSurface(ruled), _attrs())
    circle = r.Circle(r.Point3d(20, 0, 0), 2).ToNurbsCurve()
    m.Objects.AddExtrusion(r.Extrusion.Create(circle, 5, False), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    ids = {f["id"]: f for f in report["flags"]}
    assert ids["open_solids"]["severity"] == "info"
    assert ids["no_closed_solids"]["severity"] == "info"
    assert report["inventory"]["by_type"]["Brep"]["open"] == 1
    assert report["inventory"]["by_type"]["Extrusion"]["open"] == 1
    code, out, _ = _run(capsys, [path])  # default --fail-on error: info does not fail
    assert code == 0
    assert "open_solids" in out
    code, _, _ = _run(capsys, [path, "--fail-on", "warning"])
    assert code == 0  # info still does not fail on warning


@NEEDS_UNITS
def test_open_mesh_uses_inspect_definition(tmp_path):
    m = _model(tol=0.1)
    m.Objects.AddMesh(open_triangle_mesh(), _attrs())
    m.Objects.AddMesh(closed_tetra_mesh(), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    row = report["inventory"]["by_type"]["Mesh"]
    assert row == {"count": 2, "closed": 1, "open": 1, "unclassified": 0}
    ids = {f["id"] for f in report["flags"]}
    assert "open_meshes" in ids
    assert "no_closed_solids" in ids  # meshes are not counted as Brep/Extrusion solids


@NEEDS_UNITS
def test_unset_units_is_error(tmp_path, capsys):
    none = r.UnitSystem.None_ if hasattr(r.UnitSystem, "None_") else getattr(r.UnitSystem, "None")
    m = _model(units=none, tol=0.1)
    m.Objects.AddBrep(box_brep(r.BoundingBox(0, 0, 0, 1, 1, 1)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["document"]["units"] == "none"
    assert report["document"]["absolute_tolerance_mm"] is None
    assert report["flags"][0]["id"] == "units_unset"
    assert report["flags"][0]["severity"] == "error"
    code, _, err = _run(capsys, [path, "--json"])
    assert code == 1 and err == ""
    code, _, _ = _run(capsys, [path, "--fail-on", "never"])
    assert code == 0


@NEEDS_UNITS
def test_far_from_origin_is_warning(tmp_path, capsys):
    # 11 miles in millimeters, well past the 10-mile Autodesk limit.
    m = _model(tol=0.1)
    offset = 11 * 1609344.0
    m.Objects.AddBrep(box_brep(r.BoundingBox(offset, 0, 0, offset + 10, 10, 10)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["extents"]["max_distance_from_origin_mm"] > MAX_DISTANCE_FROM_ORIGIN_MM
    ids = {f["id"]: f for f in report["flags"]}
    assert ids["far_from_origin"]["severity"] == "warning"
    code, _, _ = _run(capsys, [path])
    assert code == 0  # default fail-on error
    code, out, _ = _run(capsys, [path, "--fail-on", "warning"])
    assert code == 1 and "far_from_origin" in out


@NEEDS_UNITS
def test_large_extent_is_warning(tmp_path):
    m = _model(tol=0.1)
    span = 21 * 1609344.0  # 21 miles
    m.Objects.AddBrep(box_brep(r.BoundingBox(0, 0, 0, span, 1, 1)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["extents"]["diagonal_mm"] > MAX_TOTAL_EXTENT_MM
    ids = {f["id"] for f in report["flags"]}
    assert "large_extent" in ids


@NEEDS_UNITS
def test_coarse_tolerance_is_warning(tmp_path):
    m = _model(tol=1.0)  # 1 mm vs recommended 0.1 mm
    m.Objects.AddBrep(box_brep(r.BoundingBox(0, 0, 0, 10, 10, 10)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    ids = {f["id"]: f for f in report["flags"]}
    assert ids["tolerance_coarser_than_guide"]["severity"] == "warning"
    assert "1 millimeter" in ids["tolerance_coarser_than_guide"]["message"] or "1 millimetre" in ids["tolerance_coarser_than_guide"]["message"] or "1 millimeters" in ids["tolerance_coarser_than_guide"]["message"]


@NEEDS_UNITS
def test_feet_uses_listed_guide_tolerance(tmp_path):
    m = _model(units=r.UnitSystem.Feet, tol=0.0005)
    m.Objects.AddBrep(box_brep(r.BoundingBox(0, 0, 0, 1, 1, 1)), _attrs())
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["document"]["units"] == "feet"
    assert report["document"]["recommended_absolute_tolerance"] == pytest.approx(0.0005)
    assert report["document"]["recommended_source"] == "listed for feet"
    assert all(f["id"] != "tolerance_coarser_than_guide" for f in report["flags"])


@NEEDS_UNITS
def test_block_definition_geometry_is_not_a_model_object(tmp_path):
    m = _model(tol=0.1)
    geom = box_brep(r.BoundingBox(0, 0, 0, 2, 2, 2))
    attrs = r.ObjectAttributes()
    attrs.Name = "definition-box"
    attrs.Mode = r.ObjectMode.InstanceDefinitionObject
    m.Objects.AddBrep(geom, attrs)
    # A visible model curve so the file is not empty of model objects.
    m.Objects.AddCurve(r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(1, 0, 0)))
    path = _write(tmp_path, m)
    report = inspect_path(str(path))
    assert report["inventory"]["model_objects"] == 1
    assert report["inventory"]["block_definition_objects"] == 1
    assert "Brep" not in report["inventory"]["by_type"]
    assert report["inventory"]["by_type"]["LineCurve"]["count"] == 1


@NEEDS_UNITS
def test_json_round_trip_and_version(tmp_path, capsys):
    m = _model(tol=0.1)
    m.Objects.AddPoint(r.Point3d(1, 2, 3))
    path = _write(tmp_path, m)
    code, out, err = _run(capsys, [path, "--json"])
    assert code == 0 and err == ""
    data = json.loads(out)
    assert data["tool"] == "3dm-handover"
    assert data["schema_version"] == "1.0"
    assert data["inventory"]["by_type"]["Point"]["count"] == 1
    text = render_text(data)
    assert "Point: 1" in text
    code, out, _ = _run(capsys, ["--version"])
    assert code == 0
    assert out.startswith("3dm-handover ")
    assert "rhino3dm" in out


def test_missing_and_non_3dm_exit_2(tmp_path, capsys):
    missing = tmp_path / "no-such.3dm"
    code, _, err = _run(capsys, [missing])
    assert code == 2 and "not found" in err
    other = tmp_path / "notes.txt"
    other.write_text("hello", encoding="utf-8")
    code, _, err = _run(capsys, [other])
    assert code == 2 and "not a .3dm file" in err
    code, _, err = _run(capsys, [tmp_path])
    assert code == 2 and "folder" in err


def test_help_lists_exit_codes(capsys):
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "exit codes:" in out
    assert "does not run Rhino or Revit" in out
