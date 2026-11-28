"""Pure-Python mesh checks over vertex positions and faces.

Inputs are plain data, as returned by _rh.mesh_arrays():
  points: list of (x, y, z) doubles
  faces:  list of (a, b, c, d) vertex indices; a triangle has c == d

Positions are compared exactly (stored doubles, no tolerance). No rhino3dm
import here, so every function is testable with literal tuples.
"""

from __future__ import annotations

import math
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
    edges), and every connected piece of the mesh encloses some volume (see
    encloses_volume). An edge with one face is naked; an edge with three or more
    faces is non-manifold, and such a mesh is not closed either. A mesh with no
    edges is not closed. Faces lying on top of each other, such as a quad plus the
    two triangles that cover it, or two copies of one face, use every edge twice
    but enclose no volume, so they are not closed.
    """
    return closed_from_counts(edge_face_counts(points, faces)) and encloses_volume(points, faces)


# A connected piece of a closed mesh whose enclosed volume is at most this fraction
# of the cube of its bounding-box diagonal counts as enclosing no volume. Faces that
# lie exactly on top of each other give exactly 0; the margin only absorbs rounding
# when the doubled faces are split along different diagonals. A real 1 m x 1 m plate
# 0.0001 mm thick is about 3.5e-8 of its diagonal cubed, far above this.
ZERO_VOLUME_RATIO = 1e-12


def _corner_ring(pid: Sequence[int], face: Face) -> list[int]:
    """Position ids of a face's corners with zero-length steps removed."""
    r = [pid[i] for i in ring(face)]
    out = [u for j, u in enumerate(r) if u != r[j - 1]] if len(set(r)) > 1 else []
    return out


def encloses_volume(points: Sequence[Point], faces: Sequence[Face]) -> bool:
    """False when a connected piece of the mesh encloses no volume.

    Meant for meshes whose edges are each used by exactly two faces. Faces are
    joined into pieces across shared edges and given one consistent winding per
    piece (a face stored with the other winding is turned, not reported, so a
    closed box with one flipped face still encloses its volume). The enclosed
    volume of each piece is the exact sum (math.fsum) of signed tetrahedra from
    the piece's bounding-box centre to its faces, split into triangles from the
    first corner. Each tetrahedron is computed with its corners in a fixed order,
    so two faces on top of each other with opposite winding cancel exactly. A piece
    that cannot be wound consistently is left to the edge-count test (True).
    """
    pid = position_ids(points)
    pos: dict[int, Point] = {}
    for i, k in enumerate(pid):
        pos.setdefault(k, tuple(points[i]))  # type: ignore[arg-type]
    n = len(points)
    rings: list[list[int]] = []
    uses: dict[tuple[int, int], list[tuple[int, int]]] = {}  # edge -> [(ring index, +1 if u->w with u < w)]
    for face in faces:
        if not in_range(face, n):
            continue
        r = _corner_ring(pid, face)
        if len(r) < 2:
            continue
        fi = len(rings)
        rings.append(r)
        for j in range(len(r)):
            u, w = r[j], r[(j + 1) % len(r)]
            e, d = ((u, w), 1) if u < w else ((w, u), -1)
            uses.setdefault(e, []).append((fi, d))
    adj: list[list[tuple[int, int]]] = [[] for _ in rings]  # (other ring, +1 same winding / -1 flipped)
    for lst in uses.values():
        if len(lst) != 2:
            continue
        (a, da), (b, db) = lst
        rel = 1 if da != db else -1
        adj[a].append((b, rel))
        if b != a:
            adj[b].append((a, rel))
    winding = [0] * len(rings)
    for start in range(len(rings)):
        if winding[start]:
            continue
        winding[start] = 1
        piece, stack, orientable = [start], [start], True
        while stack:
            a = stack.pop()
            for b, rel in adj[a]:
                want = winding[a] * rel
                if not winding[b]:
                    winding[b] = want
                    piece.append(b)
                    stack.append(b)
                elif winding[b] != want:
                    orientable = False
        if orientable and _piece_volume_is_zero([rings[i] for i in piece], [winding[i] for i in piece], pos):
            return False
    return True


def _piece_volume_is_zero(rings: list[list[int]], winding: list[int], pos: dict[int, Point]) -> bool:
    ids = {k for r in rings for k in r}
    lo = [min(pos[k][a] for k in ids) for a in range(3)]
    hi = [max(pos[k][a] for k in ids) for a in range(3)]
    cx, cy, cz = ((lo[a] + hi[a]) / 2 for a in range(3))
    diag2 = sum((hi[a] - lo[a]) ** 2 for a in range(3))
    if diag2 == 0.0:
        return True
    rel = {k: (pos[k][0] - cx, pos[k][1] - cy, pos[k][2] - cz) for k in ids}
    terms: list[float] = []
    add = terms.append
    for r, s in zip(rings, winding):
        a0 = r[0]
        for j in range(1, len(r) - 1):
            i, k, m = a0, r[j], r[j + 1]
            # put the corners in ascending id order; each swap flips the sign
            if i > k:
                i, k, s2 = k, i, -s
            else:
                s2 = s
            if k > m:
                k, m, s2 = m, k, -s2
                if i > k:
                    i, k, s2 = k, i, -s2
            p, q, t = rel[i], rel[k], rel[m]
            add(s2 * (p[0] * (q[1] * t[2] - q[2] * t[1])
                      - p[1] * (q[0] * t[2] - q[2] * t[0])
                      + p[2] * (q[0] * t[1] - q[1] * t[0])))
    volume = abs(math.fsum(terms)) / 6.0
    return volume <= ZERO_VOLUME_RATIO * diag2 ** 1.5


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
