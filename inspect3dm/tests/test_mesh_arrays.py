"""Mesh positions are read in double precision; bulk and per-face face reads agree."""

import pytest

from inspect3dm import _rh
from inspect3dm.inspector import max_faces_per_edge

import make_fixtures as mf

FAR = 1e6
# Three small triangles 1e6 from the origin, 0.01 apart. In float32 every vertex
# rounds to the same point; the double-precision vertices are distinct.
FAR_PTS = [(FAR + dx, FAR + dy, 0.0) for dx, dy in [(0, 0), (0.01, 0), (0, 0.01), (0.01, 0.01), (-0.01, 0)]]


def test_mesh_arrays_reads_double_precision_positions():
    mesh = mf.mesh_from(FAR_PTS[:3], [(0, 1, 2)])
    points, faces = _rh.mesh_arrays(mesh)
    assert points[1] == pytest.approx((FAR + 0.01, FAR, 0.0), abs=1e-9)
    assert len(set(points)) == 3
    assert faces == [(0, 1, 2, 2)]


def test_mesh_arrays_bulk_and_per_face_paths_agree():
    pts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, 0, 0)]
    mesh = mf.mesh_from(pts, [(0, 1, 2, 3), (1, 4, 2), (3, 2, 1, 0)])
    _points, faces = _rh.mesh_arrays(mesh)
    assert faces == _rh.mesh_faces_indexed(mesh)
    assert faces == [(0, 1, 2, 3), (1, 4, 2, 2), (3, 2, 1, 0)]


def test_non_manifold_count_uses_double_precision():
    # Two triangles sharing edge 0-1 only: manifold. Read in float32, all five
    # vertices merge and the count would be wrong.
    mesh = mf.mesh_from(FAR_PTS, [(0, 1, 2), (1, 0, 4)])
    assert max_faces_per_edge(mesh) == 2
