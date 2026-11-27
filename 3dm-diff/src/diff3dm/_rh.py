"""rhino3dm 8.x / 9.x compatibility helpers.

This file is kept byte-identical in inspect3dm (src/inspect3dm/_rh.py) and
3dm-diff (src/diff3dm/_rh.py); a test in each tool checks that. Each tool
ships its own copy so the tools stay independently installable.

Rule: feature-detect, never compare version strings. Only API-shape
differences are handled here. Any other error is raised to the caller, which
reports it instead of skipping the object silently.

Known differences (rhino3dm docs/migrating-to-9, branch 9.x, read 2026-11-17):
- ObjectAttributes.Id            -> ObjectId (8.35 has only Id)
- Layer.Visible / Layer.Locked   -> IsVisible / IsLocked
- GeometryBase.IsValidWithLog    property returning (ok, log) -> method
- GeometryBase.GetBoundingBox()  no-arg form removed; 8.x rejects (True) (rhino3dm#721)
- NurbsCurve control point .W    -> .Weight (X, Y, Z stay homogeneous in both)
- File3dm.Strings                no len()/indexing in 9.x -> Count, GetKey(i), GetValue(i)
- File3dm.Read(missing path)     returns None in 8.x, raises FileNotFoundError in 9.x
- File3dm.ReadArchiveVersion(missing path)  returns 0 in 8.x, raises FileNotFoundError in 9.x
"""

from __future__ import annotations

from typing import Any


def object_id(attrs) -> str:
    """Object GUID as a string."""
    oid = getattr(attrs, "ObjectId", None)
    if oid is None:
        oid = attrs.Id
    return str(oid)


def layer_visible(layer) -> bool:
    return bool(layer.IsVisible if hasattr(layer, "IsVisible") else layer.Visible)


def layer_locked(layer) -> bool:
    return bool(layer.IsLocked if hasattr(layer, "IsLocked") else layer.Locked)


def validity(geom) -> tuple[bool, str]:
    """(is_valid, openNURBS log text). Raises if the object cannot be evaluated."""
    v = geom.IsValidWithLog
    ok, log = v() if callable(v) else v
    return bool(ok), str(log or "")


def bbox(geom) -> Any:
    """Bounding box: accurate overload where it exists (9.x), else the no-arg form (8.x)."""
    try:
        return geom.GetBoundingBox(True)
    except TypeError:
        return geom.GetBoundingBox()


def control_point_xyzw(p) -> tuple[float, float, float, float]:
    """Homogeneous (x*w, y*w, z*w, w) of a NURBS control point."""
    w = p.Weight if hasattr(p, "Weight") else p.W
    return p.X, p.Y, p.Z, w


def read_model(rhino3dm_module, path: str):
    """File3dm.Read that returns None for a missing or unreadable file on 8.x and 9.x."""
    try:
        return rhino3dm_module.File3dm.Read(str(path))
    except FileNotFoundError:
        return None


def document_strings(model) -> list[tuple[str, str]]:
    """Document user text as (key, value) pairs (9.x: Count/GetKey/GetValue, no len or indexing)."""
    table = model.Strings
    if hasattr(table, "GetKey"):
        return [(str(table.GetKey(i)), str(table.GetValue(i))) for i in range(table.Count)]
    return [(str(k), str(v)) for k, v in (table[i] for i in range(len(table)))]


def reader_major(rhino3dm_module) -> int | None:
    """Major version of the installed rhino3dm (8 for 8.35.0, 9 for 9.2.0b1), or None."""
    try:
        return int(str(getattr(rhino3dm_module, "__version__", "")).split(".")[0])
    except ValueError:
        return None


def archive_version(rhino3dm_module, path: str) -> int | None:
    """openNURBS archive version from the file header (e.g. 80, 90), or None if unknown.

    Read before File3dm.Read so the version is known even when the full read fails.
    """
    try:
        v = int(rhino3dm_module.File3dm.ReadArchiveVersion(str(path)))
    except (FileNotFoundError, OSError, TypeError, ValueError):
        return None
    return v if v > 0 else None


def rhino_version(archive: int | None) -> int | None:
    """Rhino major for an archive version: 90 -> 9. Versions below 50 (Rhino 1-4) are returned as stored."""
    if archive is None:
        return None
    return archive // 10 if archive >= 50 else archive


def archive_provenance(rhino3dm_module, path: str, model=None) -> dict:
    """Where the file came from: archive version, Rhino major, and the creator strings.

    created_by / last_edited_by are "" when the file does not record them
    (files written by rhino3dm leave them empty).
    """
    av = archive_version(rhino3dm_module, path)
    rv = rhino_version(av)
    reader = reader_major(rhino3dm_module)
    return {
        "archive_version": av,
        "rhino_version": rv,
        "created_by": str(getattr(model, "CreatedBy", "") or "") if model is not None else "",
        "last_edited_by": str(getattr(model, "LastEditedBy", "") or "") if model is not None else "",
        "newer_than_reader": bool(rv is not None and reader is not None and av >= 50 and rv > reader),
    }


def mesh_arrays(mesh) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int, int]]]:
    """Mesh vertex positions (double precision) and faces as (a, b, c, d); triangles have c == d.

    Positions come from Vertices.ToPoint3dArray(), never Vertices[i]: indexing returns
    the float32 copy even when the mesh stores double-precision vertices, which merges
    distinct points far from the origin. Faces use the bulk Faces.ToIntArray(False)
    where it exists (9.x), else per-face indexing (8.x).
    """
    points = [(p.X, p.Y, p.Z) for p in mesh.Vertices.ToPoint3dArray()]
    faces = mesh.Faces
    if hasattr(faces, "ToIntArray"):
        flat = list(faces.ToIntArray(False))
        quads = [tuple(flat[i:i + 4]) for i in range(0, len(flat), 4)]
    else:
        quads = mesh_faces_indexed(mesh)
    return points, quads  # type: ignore[return-value]


def mesh_faces_indexed(mesh) -> list[tuple[int, int, int, int]]:
    """Faces read one at a time with Faces[i] (both versions); reference path for mesh_arrays."""
    faces = mesh.Faces
    return [tuple(faces[i]) for i in range(len(faces))]  # type: ignore[misc]


# Geometry classes renamed in rhino3dm 9.x, mapped to the 8.x name used in reports.
_TYPE_NAMES = {"InstanceReferenceGeometry": "InstanceReference"}


def geometry_type_name(geom) -> str:
    """Class name of a geometry object for reports, the same on rhino3dm 8.x and 9.x.

    A placed block is InstanceReference in 8.x and InstanceReferenceGeometry in 9.x;
    both are reported as InstanceReference. None gives "Unknown".
    """
    if geom is None:
        return "Unknown"
    name = type(geom).__name__
    return _TYPE_NAMES.get(name, name)
