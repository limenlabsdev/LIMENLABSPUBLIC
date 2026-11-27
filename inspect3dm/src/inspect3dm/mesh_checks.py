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


def max_faces_per_edge(points: Sequence[Point], faces: Sequence[Face]) -> int:
    """Largest number of faces that share one edge (vertices merged by position)."""
    pid = position_ids(points)
    n = len(points)
    counts: dict[tuple[int, int], int] = {}
    for face in faces:
        if not in_range(face, n):
            continue  # left to the validity rule
        r = [pid[i] for i in ring(face)]
        for j in range(len(r)):
            u, w = r[j], r[(j + 1) % len(r)]
            if u == w:
                continue
            e = (u, w) if u < w else (w, u)
            counts[e] = counts.get(e, 0) + 1
    return max(counts.values(), default=0)
