"""Mesh degenerate and duplicate faces (Rhino Check categories), on synthetic meshes."""

import json
import random

import pytest

from inspect3dm import inspect_file, load_profile, mesh_checks as mc
from inspect3dm import inspector
from inspect3dm.profile import ProfileError

import make_fixtures as mf

K = 4e-6
SQ = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]


def arrays(pts, faces):
    """Faces as (a, b, c, d) the way _rh.mesh_arrays returns them."""
    return [tuple(p) for p in pts], [tuple(f) if len(f) == 4 else (f[0], f[1], f[2], f[2]) for f in faces]


def degen(pts, faces):
    return mc.degenerate_faces(*arrays(pts, faces), K)


def dups(pts, faces):
    return mc.duplicate_faces(*arrays(pts, faces))


# --- pure functions ------------------------------------------------------

def test_t1_duplicate_same_indices():
    assert dups(SQ[:3], [(0, 1, 2), (0, 1, 2)]) == [(1, 0)]


def test_t2_duplicate_flipped_orientation():
    assert dups(SQ[:3], [(0, 1, 2), (2, 1, 0)]) == [(1, 0)]


def test_t3_duplicate_unwelded_copy():
    pts = SQ[:3] + SQ[:3]
    assert dups(pts, [(0, 1, 2), (4, 5, 3)]) == [(1, 0)]


def test_triangle_never_equals_quad_and_three_copies_count_two():
    pts = SQ + [(0.5, 0.5, 0)]
    assert dups(pts, [(0, 1, 2), (0, 1, 2, 3)]) == []
    assert dups(SQ[:3], [(0, 1, 2), (1, 2, 0), (2, 0, 1)]) == [(1, 0), (2, 0)]


def test_t4_collinear_repeated_index_coincident_corners():
    assert degen([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)]) == [0]
    assert degen(SQ[:3], [(0, 1, 1)]) == [0]
    assert degen([(0, 0, 0), (0, 0, 0), (1, 0, 0)], [(0, 1, 2)]) == [0]


def test_t5_controls_not_flagged():
    assert degen(SQ[:3], [(0, 1, 2)]) == []
    assert degen(SQ, [(0, 1, 2, 3)]) == []
    assert degen([(0, 0, 0), (1, 0, 0), (0.5, 1e-3, 0)], [(0, 1, 2)]) == []  # thin but valid
    box_pts = [(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
    box = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    assert degen(box_pts, box) == [] and dups(box_pts, box) == []
    n = 300
    grid_pts = [(float(i), float(j), 0.0) for j in range(n + 1) for i in range(n + 1)]
    grid = [(j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i)
            for j in range(n) for i in range(n)]
    assert degen(grid_pts, grid) == [] and dups(grid_pts, grid) == []


def test_t6_quad_with_three_collinear_corners():
    assert degen([(0, 0, 0), (1, 0, 0), (2, 0, 0), (1, 1, 0)], [(0, 1, 2, 3)]) == [0]


def test_t7_sliver_with_tiny_edge_is_degenerate():
    assert degen([(0, 0, 0), (1, 0, 0), (1, 1e-9, 0)], [(0, 1, 2)]) == [0]


def test_out_of_range_faces_are_skipped():
    assert degen(SQ[:3], [(0, 1, 7)]) == []
    assert dups(SQ[:3], [(0, 1, 7), (0, 1, 7)]) == []


def test_t10_random_collinear_flagged_random_triangles_not():
    rng = random.Random(20261127)
    pts, faces = [], []
    for _ in range(1000):
        p = [rng.uniform(-100, 100) for _ in range(3)]
        q = [rng.uniform(-100, 100) for _ in range(3)]
        t = rng.uniform(0.1, 0.9)
        s = [p[k] + t * (q[k] - p[k]) for k in range(3)]
        base = len(pts)
        pts += [tuple(p), tuple(q), tuple(s)]
        faces.append((base, base + 1, base + 2))
    assert len(degen(pts, faces)) == 1000

    pts, faces = [], []
    while len(faces) < 1000:
        tri = [tuple(rng.uniform(-100, 100) for _ in range(3)) for _ in range(3)]
        if mc.relative_area(*tri) < 1e-4:
            continue
        base = len(pts)
        pts += tri
        faces.append((base, base + 1, base + 2))
    assert degen(pts, faces) == []


# --- inspector, rhino3dm meshes -------------------------------------------

@pytest.fixture(scope="module")
def strict():
    return load_profile("strict")


def mesh_rules(res):
    return {f.rule: f for f in res.findings if f.rule.startswith("mesh_")}


def run(tmp_path, profile, *meshes, name="m.3dm"):
    path = mf.write(mf.mesh_model(*meshes), tmp_path / name)
    return inspect_file(str(path), profile)


def test_t4_collinear_is_valid_but_flagged(tmp_path, strict):
    mesh = mf.mesh_from([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)])
    assert mesh.IsValid  # openNURBS does not catch it, which is why the rule exists
    f = mesh_rules(run(tmp_path, strict, mesh))["mesh_degenerate_faces"]
    assert f.count == 1 and f.faces == [0] and f.severity == "error" and f.certainty == "certain"
    assert f.message.startswith("Mesh has 1 degenerate face (zero area or repeated corners): face 0.")


def test_t9_far_from_origin_double_precision_not_flagged(tmp_path, strict):
    far = [(1e6, 1e6, 0), (1e6 + 0.01, 1e6, 0), (1e6, 1e6 + 0.01, 0)]
    found = mesh_rules(run(tmp_path, strict, mf.mesh_from(far, [(0, 1, 2)])))
    assert "mesh_degenerate_faces" not in found and "mesh_duplicate_faces" not in found


def test_t11_json_round_trip(tmp_path, run_cli):
    sq = mf.mesh_from(SQ, [(0, 1, 2), (2, 1, 0)] + [(0, 1, 1)] * 12)
    path = mf.write(mf.mesh_model(sq), tmp_path / "defects.3dm")
    code, out, _err = run_cli("--profile", "strict", "--format", "json", path)
    doc = json.loads(out)
    assert doc["schema_version"] == "1.2"
    rows = {f["rule"]: f for f in doc["files"][0]["findings"]}
    d, u = rows["mesh_degenerate_faces"], rows["mesh_duplicate_faces"]
    assert d["count"] == 12 and d["faces"] == list(range(2, 12)) and len(d["faces"]) == 10
    assert u["count"] == 12 and u["faces"] == [1] + list(range(3, 12))
    assert "e.g. faces 2, 3, 4" in d["message"]
    assert "e.g. face 1 duplicates face 0" in u["message"]
    assert all("count" not in f for r, f in rows.items() if r not in ("mesh_degenerate_faces", "mesh_duplicate_faces"))
    assert code == 1


def test_default_profile_has_no_mesh_findings(tmp_path):
    mesh = mf.mesh_from(SQ[:3], [(0, 1, 2), (0, 1, 2)])
    assert not mesh_rules(run(tmp_path, load_profile("default"), mesh))


def test_rules_can_be_switched_off(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\ncheck_duplicate_faces = false\n'
                 'check_degenerate_faces = false\ncheck_short_edges = false\n')
    mesh = mf.mesh_from([(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2), (0, 1, 2)])
    found = mesh_rules(run(tmp_path, load_profile(str(p)), mesh))
    assert "mesh_degenerate_faces" not in found and "mesh_duplicate_faces" not in found
    assert "mesh_short_edges" not in found


def test_t12_face_cap_gives_info_only(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nmax_faces = 10\nrequire_closed = false\nrequire_manifold = false\n')
    mesh = mf.mesh_from(SQ[:3], [(0, 1, 2)] * 12)
    res = run(tmp_path, load_profile(str(p)), mesh)
    found = mesh_rules(res)
    assert list(found) == ["mesh_checks_skipped"]
    f = found["mesh_checks_skipped"]
    assert f.severity == "info" and f.count == 12
    assert "12 faces, above the limit of 10" in f.message
    assert res.errors == 0 and res.warnings == 0


def test_t12_exception_becomes_tool_error(tmp_path, strict, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic")
    monkeypatch.setattr(inspector.mesh_checks, "duplicate_faces", boom)
    res = run(tmp_path, strict, mf.mesh_from(SQ[:3], [(0, 1, 2)]))
    errs = [f for f in res.findings if f.rule == "tool_error"]
    assert len(errs) == 1 and "mesh checks" in errs[0].message and errs[0].severity == "info"


@pytest.mark.parametrize("body,needle", [
    ("check_duplicate_faces = 1\n", "check_duplicate_faces must be true or false"),
    ("degenerate_relative_area = \"small\"\n", "degenerate_relative_area must be a number"),
    ("degenerate_relative_area = 0\n", "degenerate_relative_area must be greater than 0"),
    ("max_faces = 1.5\n", "max_faces must be a whole number"),
    ("max_faces = 0\n", "max_faces must be greater than 0"),
    ("short_edge_factor = -1\n", "short_edge_factor must be greater than 0"),
    ("short_edge_length_mm = 0\n", "short_edge_length_mm must be greater than 0"),
    ("short_edge_severity = \"high\"\n", 'short_edge_severity must be "error" or "warning"'),
])
def test_t14_profile_validation(tmp_path, body, needle):
    p = tmp_path / "p.toml"
    p.write_text("[rules.mesh]\n" + body)
    with pytest.raises(ProfileError) as e:
        load_profile(str(p))
    assert needle in str(e.value)


# --- short edges ----------------------------------------------------------

def short(pts, faces, limit=1e-3):
    return mc.short_edges(*arrays(pts, faces), limit)


def test_short_edges_pure():
    assert short(SQ, [(0, 1, 2, 3)]) == (0, None, None)
    count, shortest, at = short([(0, 0, 0), (1, 0, 0), (1, 1e-9, 0)], [(0, 1, 2)])
    assert count == 1 and shortest == pytest.approx(1e-9) and at == pytest.approx((1, 5e-10, 0))
    # Zero-length edge: two indices at one position; the shared seam of two
    # unwelded triangles counts once.
    pts = [(0, 0, 0), (1, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0), (0, 1, 0)]
    assert short(pts, [(0, 1, 2, 3)])[:2] == (1, 0.0)
    assert short(pts, [(0, 1, 3), (2, 4, 5)])[0] == 0
    assert short(SQ[:3], [(0, 1, 1)])[0] == 0  # repeated index: left to the degenerate rule


def test_t7_sliver_short_edge_in_strict(tmp_path, strict):
    mesh = mf.mesh_from([(0, 0, 0), (1, 0, 0), (1, 1e-9, 0)], [(0, 1, 2)])
    found = mesh_rules(run(tmp_path, strict, mesh))
    f = found["mesh_short_edges"]
    assert f.count == 1 and f.measured == pytest.approx(1e-9, rel=1e-3) and f.threshold == 0.001
    assert f.units == "millimeters" and f.severity == "warning" and f.certainty == "certain"
    assert f.message.startswith("Mesh has 1 edge shorter than the model tolerance of 0.001 millimeters")
    assert "mesh_degenerate_faces" in found


def test_t8_zero_length_edge(tmp_path, strict):
    pts = [(0, 0, 0), (1, 0, 0), (1, 0, 0), (0, 1, 0)]
    f = mesh_rules(run(tmp_path, strict, mf.mesh_from(pts, [(0, 1, 2, 3)])))["mesh_short_edges"]
    assert f.measured == 0 and "(zero length)" in f.message


def test_short_edge_length_mm_and_severity(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nshort_edge_length_mm = 2.0\n'
                 'short_edge_severity = "error"\n')
    f = mesh_rules(run(tmp_path, load_profile(str(p)), mf.mesh_from(SQ, [(0, 1, 2, 3)])))["mesh_short_edges"]
    assert f.count == 4 and f.threshold == 2.0 and f.severity == "error"
    assert "shorter than 2 millimeters" in f.message


def test_short_edge_factor_scales_tolerance(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nshort_edge_factor = 2000.0\n')
    f = mesh_rules(run(tmp_path, load_profile(str(p)), mf.mesh_from(SQ, [(0, 1, 2, 3)])))["mesh_short_edges"]
    assert f.count == 4 and f.threshold == 2.0
    assert "shorter than 2000 x the model tolerance" in f.message


@pytest.mark.skipif(not mf.CAN_SET_UNITS, reason=mf.NEEDS_UNIT_SETTER)
def test_short_edge_length_mm_without_units_is_skipped(tmp_path):
    import rhino3dm as r
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nshort_edge_length_mm = 2.0\n')
    m = mf.mesh_model(mf.mesh_from(SQ, [(0, 1, 2, 3)]))
    m.Settings.ModelUnitSystem = r.UnitSystem.None_ if hasattr(r.UnitSystem, "None_") else getattr(r.UnitSystem, "None")
    res = inspect_file(str(mf.write(m, tmp_path / "nounits.3dm")), load_profile(str(p)))
    found = mesh_rules(res)
    assert "mesh_short_edges" not in found
    assert found["mesh_short_edges_skipped"].severity == "info"


def test_zero_tolerance_is_skipped(tmp_path, strict):
    m = mf.mesh_model(mf.mesh_from(SQ, [(0, 1, 2, 3)]))
    m.Settings.ModelAbsoluteTolerance = 0.0
    found = mesh_rules(inspect_file(str(mf.write(m, tmp_path / "tol0.3dm")), strict))
    assert "mesh_short_edges" not in found
    assert found["mesh_short_edges_skipped"].severity == "info"
