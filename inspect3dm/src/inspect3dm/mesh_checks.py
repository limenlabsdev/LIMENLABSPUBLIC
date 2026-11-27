"""Pure-Python mesh checks over vertex positions and faces.

Inputs are plain data, as returned by _rh.mesh_arrays():
  points: list of (x, y, z) doubles
  faces:  list of (a, b, c, d) vertex indices; a triangle has c == d

Positions are compared exactly (stored doubles, no tolerance). No rhino3dm
import here, so every function is testable with literal tuples.
"""

from __future__ import annotations

from typing import Sequence

Point = tuple[float, float, float]
Face = tuple[int, int, int, int]


def ring(face: Face) -> tuple[int, ...]:
    """Corner indices of a face: 3 for a triangle (c == d), else 4."""
    a, b, c, d = face
    return (a, b, c) if c == d else (a, b, c, d)


def in_range(face: Face, n_points: int) -> bool:
    return all(0 <= i < n_points for i in face)


def position_ids(points: Sequence[Point]) -> list[int]:
    """One id per vertex; vertices at exactly the same position share an id."""
    seen: dict[Point, int] = {}
    return [seen.setdefault(tuple(p), len(seen)) for p in points]  # type: ignore[arg-type]


def edge_face_counts(points: Sequence[Point], faces: Sequence[Face]) -> dict[tuple[int, int], int]:
    """Number of face uses of every undirected edge, with vertices merged by exact position.

    Each in-range face walks its corner ring (3 or 4 corners). A step between two
    corners at the same position is a zero-length edge and is skipped, so a quad
    with one zero-length edge counts as the triangle it really is, and a face whose
    corners are all at one position adds nothing. A face that folds back over an
    edge, e.g. (a, b, b), uses that edge twice. Out-of-range faces are skipped (the
    validity rule reports them).
    """
    pid = position_ids(points)
    n = len(points)
    counts: dict[tuple[int, int], int] = {}
    for face in faces:
        if not in_range(face, n):
            continue
        r = [pid[i] for i in ring(face)]
        for j in range(len(r)):
            u, w = r[j], r[(j + 1) % len(r)]
            if u == w:
                continue
            e = (u, w) if u < w else (w, u)
            counts[e] = counts.get(e, 0) + 1
    return counts


def max_faces_per_edge(points: Sequence[Point], faces: Sequence[Face]) -> int:
    """Largest number of faces that share one edge (vertices merged by position)."""
    return max(edge_face_counts(points, faces).values(), default=0)


def closed_from_counts(counts: dict[tuple[int, int], int]) -> bool:
    """True when there is at least one edge and every edge is used by exactly two faces."""
    return bool(counts) and all(c == 2 for c in counts.values())


def is_closed(points: Sequence[Point], faces: Sequence[Face]) -> bool:
    """Closed (watertight) test that does not depend on the rhino3dm version.

    Closed means every undirected edge, with vertices merged by exact position,
    is used by exactly two faces (see edge_face_counts for zero-length and folded
    edges). An edge with one face is naked; an edge with three or more faces is
    non-manifold, and such a mesh is not closed either. A mesh with no edges is
    not closed. Two faces with the same corners in opposite order make a closed,
    zero-volume shell; the duplicate-face rule reports them.
    """
    return closed_from_counts(edge_face_counts(points, faces))


def relative_area(p: Point, q: Point, s: Point) -> float:
    """|cross product| / (longest edge)^2 for the corner triple p, q, s.

    This is the triangle's height divided by its longest edge, so it does not
    depend on the size of the mesh. 0.0 when all three points coincide.
    """
    u = (q[0] - p[0], q[1] - p[1], q[2] - p[2])
    w = (s[0] - p[0], s[1] - p[1], s[2] - p[2])
    v = (s[0] - q[0], s[1] - q[1], s[2] - q[2])
    cx = u[1] * w[2] - u[2] * w[1]
    cy = u[2] * w[0] - u[0] * w[2]
    cz = u[0] * w[1] - u[1] * w[0]
    lmax2 = max(u[0] ** 2 + u[1] ** 2 + u[2] ** 2,
                w[0] ** 2 + w[1] ** 2 + w[2] ** 2,
                v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    if lmax2 == 0.0:
        return 0.0
    return (cx * cx + cy * cy + cz * cz) ** 0.5 / lmax2


def is_degenerate(points: Sequence[Point], face: Face, k: float) -> bool:
    """Zero area within floating-point resolution, or repeated corners.

    Repeated corners: the same vertex index twice (other than a triangle's c == d)
    or two corners at exactly the same position. Zero area: some corner triple has
    relative_area <= k (one triple for a triangle; abc, bcd, cda, dab for a quad,
    which covers the sub-triangles of both diagonals).
    """
    r = ring(face)
    if len(set(r)) < len(r):
        return True
    pos = [tuple(points[i]) for i in r]
    if len(set(pos)) < len(pos):
        return True
    n = len(pos)
    triples = [(0, 1, 2)] if n == 3 else [(0, 1, 2), (1, 2, 3), (2, 3, 0), (3, 0, 1)]
    return any(relative_area(pos[i], pos[j], pos[m]) <= k for i, j, m in triples)  # type: ignore[arg-type]


def degenerate_faces(points: Sequence[Point], faces: Sequence[Face], k: float) -> list[int]:
    """Indices of degenerate faces, in face order. Out-of-range faces are skipped."""
    n = len(points)
    return [fi for fi, face in enumerate(faces) if in_range(face, n) and is_degenerate(points, face, k)]


def duplicate_faces(points: Sequence[Point], faces: Sequence[Face]) -> list[tuple[int, int]]:
    """(face, first face it duplicates) for every face beyond the first in a group.

    Faces are duplicates when they have the same number of corners and the same
    corner positions, regardless of orientation, start corner or vertex indices
    (an unwelded copy is a duplicate). A triangle never equals a quad.
    """
    n = len(points)
    first: dict[tuple, int] = {}
    out: list[tuple[int, int]] = []
    for fi, face in enumerate(faces):
        if not in_range(face, n):
            continue
        r = ring(face)
        key = (len(r), tuple(sorted(tuple(points[i]) for i in r)))
        j = first.setdefault(key, fi)
        if j != fi:
            out.append((fi, j))
    return out


def face_centre(points: Sequence[Point], face: Face) -> Point:
    r = ring(face)
    return (sum(points[i][0] for i in r) / len(r),
            sum(points[i][1] for i in r) / len(r),
            sum(points[i][2] for i in r) / len(r))


def short_edges(points: Sequence[Point], faces: Sequence[Face],
                limit: float) -> tuple[int, float | None, Point | None]:
    """Mesh edges shorter than `limit`: (count, shortest length, midpoint of the shortest).

    Edges are unique undirected pairs of positions over all face rings, so an
    unwelded seam (two coincident vertex pairs) is one edge. An edge between two
    different vertex indices at the same position is a zero-length edge and is
    counted once per position; a face that repeats one vertex index has no such
    edge (the degenerate-face rule reports it). Returns (0, None, None) when no
    edge is shorter than the limit.
    """
    pid = position_ids(points)
    n = len(points)
    seen: set[tuple[int, int]] = set()
    count = 0
    best: float | None = None
    best_at: Point | None = None
    for face in faces:
        if not in_range(face, n):
            continue
        r = ring(face)
        for j in range(len(r)):
            i0, i1 = r[j], r[(j + 1) % len(r)]
            if i0 == i1:
                continue
            u, w = pid[i0], pid[i1]
            e = (u, w) if u <= w else (w, u)
            if e in seen:
                continue
            seen.add(e)
            p, q = points[i0], points[i1]
            length = ((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + (q[2] - p[2]) ** 2) ** 0.5
            if length < limit:
                count += 1
                if best is None or length < best:
                    best = length
                    best_at = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, (p[2] + q[2]) / 2)
    return count, best, best_at
