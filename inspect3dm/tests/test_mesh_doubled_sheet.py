"""Open sheets whose faces are doubled must not count as closed.

A quad plus the two triangles that cover it, on the same four vertices, uses
every edge exactly twice, so an edge-count test alone calls it closed. A
triangle never duplicates a quad, so mesh_duplicate_faces does not report it
either, and that rule is skipped above max_faces anyway. Such a mesh encloses no
volume. These tests must pass unchanged on rhino3dm 8.x and 9.x.
"""

import pytest

from inspect3dm import inspect_file, load_profile, mesh_checks as mc

import make_fixtures as mf

SQ = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
TETRA = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)]
TETRA_FACES = [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]
BOX = [(x, y, z) for z in (0, 1) for y in (0, 1) for x in (0, 1)]
BOX_FACES = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
QUAD_AND_TWO_TRIS = [(0, 1, 2, 3), (0, 1, 2), (0, 2, 3)]


def quads(faces):
    return [tuple(f) if len(f) == 4 else (f[0], f[1], f[2], f[2]) for f in faces]


def closed(pts, faces):
    return mc.is_closed([tuple(map(float, p)) for p in pts], quads(faces))


# --- pure function ---------------------------------------------------------

def test_quad_and_its_two_triangles_is_not_closed():
    assert closed(SQ, QUAD_AND_TWO_TRIS) is False


def test_quad_and_triangles_on_the_other_diagonal_is_not_closed():
    assert closed(SQ, [(0, 1, 2, 3), (1, 2, 3), (1, 3, 0)]) is False


@pytest.mark.parametrize("second", [(0, 1, 2), (1, 2, 0), (2, 1, 0), (1, 0, 2)],
                         ids=["same", "rotated", "reversed", "reversed-rotated"])
def test_doubled_triangle_is_not_closed(second):
    assert closed(SQ[:3], [(0, 1, 2), second]) is False


def test_unwelded_copy_of_a_quad_is_not_closed():
    assert closed(SQ + SQ, [(0, 1, 2, 3), (4, 5, 6, 7)]) is False


def test_doubled_sheet_far_from_origin_is_not_closed():
    off = 1e6 + 0.123456789
    pts = [(x + off, y + off, z + off) for x, y, z in SQ]
    assert closed(pts, QUAD_AND_TWO_TRIS) is False


def test_doubled_curved_sheet_is_not_closed():
    # four triangles of a pyramid without its base, each doubled with the other winding
    pts = [(0, 0, 0), (2, 0, 0), (2, 2, 0), (0, 2, 0), (1, 1, 1.5)]
    sheet = [(0, 1, 4), (1, 2, 4), (2, 3, 4), (3, 0, 4)]
    assert closed(pts, sheet + [(c, b, a) for a, b, c in sheet]) is False


def test_closed_mesh_next_to_a_doubled_sheet_is_not_closed():
    pts = TETRA + [(x + 5, y, z) for x, y, z in SQ]
    faces = TETRA_FACES + [tuple(i + 4 for i in f) for f in QUAD_AND_TWO_TRIS]
    assert closed(pts, faces) is False


def test_real_closed_meshes_stay_closed():
    assert closed(TETRA, TETRA_FACES)
    assert closed(BOX, BOX_FACES)
    # two separate boxes
    assert closed(BOX + [(x + 3, y, z) for x, y, z in BOX],
                  BOX_FACES + [tuple(i + 8 for i in f) for f in BOX_FACES])


def test_closed_box_with_one_face_flipped_stays_closed():
    faces = [tuple(reversed(BOX_FACES[0]))] + BOX_FACES[1:]
    assert closed(BOX, faces)


@pytest.mark.parametrize("scale", [(1e-3, 1e-3, 1e-3), (1000, 1000, 1e-4), (1e5, 1e5, 1e5)],
                         ids=["tiny", "thin-plate", "huge"])
def test_small_thin_or_large_closed_boxes_stay_closed(scale):
    sx, sy, sz = scale
    pts = [(x * sx, y * sy, z * sz) for x, y, z in BOX]
    assert closed(pts, BOX_FACES)


def test_closed_box_far_from_origin_stays_closed():
    off = 1e7 + 0.5
    assert closed([(x + off, y + off, z + off) for x, y, z in BOX], BOX_FACES)


# --- inspector -------------------------------------------------------------

def mesh_rules(tmp_path, profile, mesh):
    path = mf.write(mf.mesh_model(mesh), tmp_path / "m.3dm")
    report = inspect_file(str(path), profile)
    return report, [f for f in report.findings if f.rule.startswith("mesh_") or f.rule == "tool_error"]


def test_quad_and_two_triangles_fails_strict(tmp_path):
    report, rows = mesh_rules(tmp_path, load_profile("strict"), mf.mesh_from(SQ, QUAD_AND_TWO_TRIS))
    closed_rows = [f for f in rows if f.rule == "mesh_not_closed"]
    assert len(closed_rows) == 1 and closed_rows[0].severity == "error"
    assert "no volume" in closed_rows[0].message
    assert report.status == "fail"


def test_doubled_sheet_above_max_faces_still_fails_strict(tmp_path):
    p = tmp_path / "p.toml"
    p.write_text('[profile]\nextends = "strict"\n[rules.mesh]\nmax_faces = 1\n')
    report, rows = mesh_rules(tmp_path, load_profile(str(p)), mf.mesh_from(SQ[:3], [(0, 1, 2), (1, 2, 0)]))
    assert [f.rule for f in rows] == ["mesh_not_closed", "mesh_checks_skipped"]
    assert report.status == "fail"


def test_closed_box_with_flipped_face_passes_closed_check(tmp_path):
    faces = [tuple(reversed(BOX_FACES[0]))] + BOX_FACES[1:]
    _report, rows = mesh_rules(tmp_path, load_profile("strict"), mf.mesh_from(BOX, faces))
    assert not any(f.rule == "mesh_not_closed" for f in rows)
