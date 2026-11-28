"""mesh_not_closed computed in Python from position-welded edge counts.

openNURBS Mesh.IsClosed gave different answers on rhino3dm 8.35.0 and 9.2.0b2
for the same degenerate mesh, so the rule no longer uses it. These tests must
pass unchanged on both versions.
"""

import pytest

from inspect3dm import inspect_file, inspector, load_profile, mesh_checks as mc

import make_fixtures as mf

TETRA = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
TETRA_FACES = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
SQ = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
BOX = [(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
BOX_FACES = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]


def quads(faces):
    return [tuple(f) if len(f) == 4 else (f[0], f[1], f[2], f[2]) for f in faces]


def closed(pts, faces):
    return mc.is_closed([tuple(p) for p in pts], quads(faces))


# --- pure function ---------------------------------------------------------

def test_closed_tetra_and_box():
    assert closed(TETRA, TETRA_FACES)
    assert closed(BOX, BOX_FACES)


def test_open_surfaces_are_not_closed():
    assert not closed(TETRA, TETRA_FACES[:3])
    assert not closed(SQ, [(0, 1, 2, 3)])
    assert not closed(SQ[:3], [(0, 1, 2)])


def test_empty_mesh_is_not_closed():
    assert not closed([], [])
    assert not closed(SQ, [])


def test_non_manifold_edge_is_not_closed():
    # two closed tetras glued along one edge: that edge has four faces
    pts = TETRA + [(1, 1, 0), (1, 1, 1)]
    faces = TETRA_FACES + [(1, 4, 2), (1, 2, 5), (2, 4, 5), (1, 5, 4)]
    assert mc.max_faces_per_edge([tuple(p) for p in pts], quads(faces)) == 4
    assert not closed(pts, faces)


def test_unwelded_closed_mesh_is_closed():
    # every face has its own vertices; positions are welded exactly
    pts, faces = [], []
    for f in TETRA_FACES:
        faces.append((len(pts), len(pts) + 1, len(pts) + 2))
        pts += [TETRA[i] for i in f]
    assert closed(pts, faces)


def test_near_but_not_identical_positions_are_not_welded():
    pts, faces = [], []
    for k, f in enumerate(TETRA_FACES):
        faces.append((len(pts), len(pts) + 1, len(pts) + 2))
        pts += [TETRA[i] for i in f]
    pts[0] = (pts[0][0] + 1e-12, pts[0][1], pts[0][2])
    assert not closed(pts, faces)


def test_far_from_origin_uses_double_precision():
    off = 1e6 + 0.123456789
    pts = [(x + off, y + off, z) for x, y, z in TETRA]
    assert closed(pts, TETRA_FACES)


def test_quad_with_zero_length_edge_acts_as_triangle():
    # box face 0 split: corner 3 duplicated as index 8, so face (0, 2, 3, 8) has
    # an edge 3 -> 8 of zero length; the rest of the box is unchanged
    pts = BOX + [BOX[3]]
    faces = [(0, 2, 3, 8), (0, 8, 1)] + BOX_FACES[1:]
    assert closed(pts, faces)


def test_opposed_triangles_are_not_closed():
    # every edge has two faces, but the two faces lie on top of each other and
    # enclose no volume (see test_mesh_doubled_sheet.py)
    assert mc.max_faces_per_edge([tuple(p) for p in SQ[:3]], quads([(0, 1, 2), (2, 1, 0)])) == 2
    assert not closed(SQ[:3], [(0, 1, 2), (2, 1, 0)])


def test_folded_faces_count_on_their_edge():
    # two opposed triangles plus 12 faces (0, 1, 1) that fold
    # back over edge 0-1, so that edge has 26 face uses: non-manifold, not closed
    pts, faces = SQ[:3], [(0, 1, 2), (2, 1, 0)] + [(0, 1, 1)] * 12
    assert mc.max_faces_per_edge([tuple(p) for p in pts], quads(faces)) == 26
    assert not closed(pts, faces)


def test_tetra_with_folded_face_is_not_closed():
    assert mc.max_faces_per_edge(TETRA, quads(TETRA_FACES + [(0, 1, 1)])) == 4
    assert not closed(TETRA, TETRA_FACES + [(0, 1, 1)])


def test_face_with_all_corners_at_one_position_has_no_edges():
    pts = TETRA + [TETRA[0], TETRA[0]]
    assert closed(pts, TETRA_FACES + [(0, 4, 5)])


def test_out_of_range_faces_are_ignored():
    assert closed(TETRA, TETRA_FACES + [(0, 1, 99)])


# --- inspector -------------------------------------------------------------

@pytest.fixture(scope="module")
def strict():
    return load_profile("strict")


def mesh_findings(tmp_path, profile, mesh):
    path = mf.write(mf.mesh_model(mesh), tmp_path / "m.3dm")
    return [f for f in inspect_file(str(path), profile).findings if f.rule.startswith("mesh_") or f.rule == "tool_error"]


def test_drift_mesh_reported_not_closed_on_every_version(tmp_path, strict):
    # closed tetra plus one face folded back over edge 0-1: Mesh.IsClosed is
    # False on rhino3dm 8.35.0 and True on 9.2.0b2 for this mesh
    mesh = mf.mesh_from(TETRA, TETRA_FACES + [(0, 1, 1)])
    rows = {f.rule: f for f in mesh_findings(tmp_path, strict, mesh)}
    f = rows["mesh_not_closed"]
    assert f.severity == "error" and f.message == "Mesh is not closed (it has naked edges)."
    assert "mesh_non_manifold" in rows


def test_unwelded_closed_mesh_passes_strict(tmp_path, strict):
    pts, faces = [], []
    for f in TETRA_FACES:
        faces.append((len(pts), len(pts) + 1, len(pts) + 2))
        pts += [TETRA[i] for i in f]
    assert mesh_findings(tmp_path, strict, mf.mesh_from(pts, faces)) == []


def test_closed_box_of_quads_passes_strict(tmp_path, strict):
    assert mesh_findings(tmp_path, strict, mf.mesh_from(BOX, BOX_FACES)) == []


def test_closed_check_is_not_capped(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nmax_faces = 2\n')
    rows = [f.rule for f in mesh_findings(tmp_path, load_profile(str(p)), mf.mesh_from(TETRA, TETRA_FACES[:3]))]
    assert rows == ["mesh_not_closed", "mesh_checks_skipped"]


def test_edge_count_exception_becomes_tool_error(tmp_path, strict, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("synthetic")
    monkeypatch.setattr(inspector.mesh_checks, "edge_face_counts", boom)
    rows = mesh_findings(tmp_path, strict, mf.mesh_from(TETRA, TETRA_FACES[:3]))
    errs = [f for f in rows if f.rule == "tool_error"]
    assert len(errs) == 1 and errs[0].severity == "info"
    assert "closed and manifold checks" in errs[0].message
    assert not any(f.rule in ("mesh_not_closed", "mesh_non_manifold") for f in rows)
