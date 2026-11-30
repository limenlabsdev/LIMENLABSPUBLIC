"""Inventory a .3dm file before a Rhino-to-Revit handover.

This command reads a saved .3dm and reports document settings, model extents,
object counts (including closed vs open solids and meshes), and a short list
of flags drawn from published Revit distance limits and the Rhino.Inside.Revit
tolerance guide. It does not run Rhino or Revit. A clean report does not mean
Revit will import the file. For short-curve and validity checks, use
``3dm-inspect --profile revit``.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import OrderedDict
from typing import Any

import rhino3dm

from . import __version__, _rh, mesh_checks, units
from .inspector import is_block_definition_object
from .report import RHINO3DM_VERSION

COMMAND = "3dm-handover"
SCHEMA_VERSION = "1.0"

# Autodesk Revit 2026 Help, "About the Maximum Distance Limit":
# all geometry should sit within 10 miles (16 km) of the internal origin;
# the modelling work plane is 20 miles (32 km) across.
# https://help.autodesk.com/cloudhelp/2026/ENU/Revit-Troubleshooting/files/GUID-3F79BF5A-F051-49F3-951E-D3E86F51BECC.htm
MAX_DISTANCE_FROM_ORIGIN_MM = 16093440.0  # 10 miles
MAX_TOTAL_EXTENT_MM = 32186880.0  # 20 miles

# McNeel, Rhino.Inside.Revit geometry guide (accessed 2026-11-29):
# recommended document absolute tolerances, by unit system.
# https://www.rhino3d.com/inside/revit/1.0/guides/rir-grasshopper
RIR_ABS_TOLERANCE_BY_UNIT = {
    "millimeters": 0.1,
    "meters": 0.0001,
    "inches": 0.006,
    "feet": 0.0005,
}
RIR_ABS_TOLERANCE_MM = 0.1  # used when the unit is not one of the four listed
RIR_GUIDE_URL = "https://www.rhino3d.com/inside/revit/1.0/guides/rir-grasshopper"
AUTODESK_EXTENTS_URL = (
    "https://help.autodesk.com/cloudhelp/2026/ENU/Revit-Troubleshooting/"
    "files/GUID-3F79BF5A-F051-49F3-951E-D3E86F51BECC.htm"
)

# Geometry classes that can be classified as closed or open solids/surfaces.
_SOLID_TYPES = {
    "Brep",
    "Extrusion",
    "Mesh",
    "SubD",
    "Surface",
    "NurbsSurface",
    "PlaneSurface",
    "RevSurface",
    "SumSurface",
    "SurfaceProxy",
}

_UNSET_UNITS = {"none", "unset"}


class ReadError(Exception):
    """A file could not be read. The message is user-facing."""


def _angle_degrees(settings) -> float | None:
    if hasattr(settings, "ModelAngleToleranceDegrees"):
        try:
            return float(settings.ModelAngleToleranceDegrees)
        except (TypeError, ValueError):
            pass
    try:
        return float(settings.ModelAngleToleranceRadians) * (180.0 / math.pi)
    except (TypeError, ValueError, AttributeError):
        return None


def _is_solid(geom) -> bool | None:
    """Closed/open classification, or None when it cannot be evaluated.

    Breps and extrusions use openNURBS ``IsSolid``. Meshes use the same
    position-merged edge-count definition as ``3dm-inspect`` 0.2.1, not
    ``Mesh.IsClosed`` (that property disagreed between rhino3dm 8.35 and 9.2
    on a doubled-face mesh). Surfaces use ``IsSolid`` when present. This is
    not a Revit import result and may differ from Rhino's Check command.
    """
    name = _rh.geometry_type_name(geom)
    try:
        if name == "Mesh":
            points, faces = _rh.mesh_arrays(geom)
            return bool(mesh_checks.is_closed(points, faces))
        if hasattr(geom, "IsSolid"):
            return bool(geom.IsSolid)
    except Exception:
        return None
    return None


def _bbox_tuple(geom) -> tuple[float, float, float, float, float, float] | None:
    if geom is None:
        return None
    try:
        bb = _rh.bbox(geom)
    except Exception:
        return None
    if bb is None or not getattr(bb, "IsValid", False):
        return None
    return (bb.Min.X, bb.Min.Y, bb.Min.Z, bb.Max.X, bb.Max.Y, bb.Max.Z)


def _union(boxes: list[tuple[float, float, float, float, float, float]]):
    if not boxes:
        return None
    xmin = min(b[0] for b in boxes)
    ymin = min(b[1] for b in boxes)
    zmin = min(b[2] for b in boxes)
    xmax = max(b[3] for b in boxes)
    ymax = max(b[4] for b in boxes)
    zmax = max(b[5] for b in boxes)
    return (xmin, ymin, zmin, xmax, ymax, zmax)


def _corner_distances(box) -> list[float]:
    xs, ys, zs = (box[0], box[3]), (box[1], box[4]), (box[2], box[5])
    return [math.sqrt(x * x + y * y + z * z) for x in xs for y in ys for z in zs]


def _diagonal(box) -> float:
    dx, dy, dz = box[3] - box[0], box[4] - box[1], box[5] - box[2]
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _recommended_tolerance(unit: str) -> tuple[float | None, float | None, str]:
    """(value in model units, value in mm, how the value was chosen)."""
    if unit in _UNSET_UNITS:
        return None, None, "not converted: the model has no units"
    if unit in RIR_ABS_TOLERANCE_BY_UNIT:
        value = RIR_ABS_TOLERANCE_BY_UNIT[unit]
        mm = units.mm_per_unit(unit)
        return value, (value * mm if mm is not None else None), f"listed for {unit}"
    mm_per = units.mm_per_unit(unit)
    if mm_per is None:
        return None, None, "not converted: unit has no millimetre factor"
    return RIR_ABS_TOLERANCE_MM / mm_per, RIR_ABS_TOLERANCE_MM, "0.1 mm converted into model units"


def _count_table(model) -> int:
    table = getattr(model, "InstanceDefinitions", None)
    if table is None:
        return 0
    try:
        return len(table)
    except TypeError:
        return int(getattr(table, "Count", 0) or 0)


def _count_views(model) -> int:
    table = getattr(model, "NamedViews", None)
    if table is None:
        return 0
    try:
        return len(table)
    except TypeError:
        return int(getattr(table, "Count", 0) or 0)


def _count_layers(model) -> int:
    table = getattr(model, "Layers", None)
    if table is None:
        return 0
    try:
        return len(table)
    except TypeError:
        return int(getattr(table, "Count", 0) or 0)


def inspect_model(model, path: str) -> dict[str, Any]:
    """Build the handover report for an already-read File3dm."""
    settings = model.Settings
    unit = units.unit_name(settings.ModelUnitSystem)
    mm_per = units.mm_per_unit(unit)
    try:
        abs_tol = float(settings.ModelAbsoluteTolerance)
    except (TypeError, ValueError, AttributeError):
        abs_tol = None
    ang = _angle_degrees(settings)
    rec_tol, rec_tol_mm, rec_how = _recommended_tolerance(unit)

    by_type: dict[str, dict[str, int]] = {}
    boxes = []
    unmeasured = 0
    model_objects = 0
    definition_objects = 0

    for obj in model.Objects:
        if is_block_definition_object(obj):
            definition_objects += 1
            continue
        model_objects += 1
        geom = obj.Geometry
        name = _rh.geometry_type_name(geom)
        row = by_type.setdefault(name, {"count": 0})
        row["count"] += 1
        if name in _SOLID_TYPES:
            row.setdefault("closed", 0)
            row.setdefault("open", 0)
            row.setdefault("unclassified", 0)
            state = _is_solid(geom)
            if state is True:
                row["closed"] += 1
            elif state is False:
                row["open"] += 1
            else:
                row["unclassified"] += 1
        box = _bbox_tuple(geom)
        if box is None:
            unmeasured += 1
        else:
            boxes.append(box)

    union = _union(boxes)
    if union is None:
        max_dist = diagonal = None
    else:
        max_dist = max(_corner_distances(union))
        diagonal = _diagonal(union)

    def to_mm(value: float | None) -> float | None:
        if value is None or mm_per is None:
            return None
        return value * mm_per

    inventory = {
        "model_objects": model_objects,
        "block_definition_objects": definition_objects,
        "block_definitions": _count_table(model),
        "named_views": _count_views(model),
        "layers": _count_layers(model),
        "by_type": OrderedDict((k, by_type[k]) for k in sorted(by_type)),
    }
    document = {
        "units": unit,
        "absolute_tolerance": abs_tol,
        "absolute_tolerance_mm": to_mm(abs_tol),
        "angle_tolerance_degrees": ang,
        "recommended_absolute_tolerance": rec_tol,
        "recommended_absolute_tolerance_mm": rec_tol_mm,
        "recommended_source": rec_how,
    }
    extents = {
        "bbox_min": list(union[:3]) if union else None,
        "bbox_max": list(union[3:]) if union else None,
        "max_distance_from_origin": max_dist,
        "max_distance_from_origin_mm": to_mm(max_dist),
        "diagonal": diagonal,
        "diagonal_mm": to_mm(diagonal),
        "object_count_measured": len(boxes),
        "object_count_unmeasured": unmeasured,
    }
    flags = _flags(document, extents, inventory)
    provenance = _rh.archive_provenance(rhino3dm, path, model)
    return {
        "tool": COMMAND,
        "tool_version": __version__,
        "rhino3dm_version": RHINO3DM_VERSION,
        "schema_version": SCHEMA_VERSION,
        "path": path,
        "file": {
            "archive_version": provenance.get("archive_version"),
            "rhino_version": provenance.get("rhino_version"),
            "created_by": provenance.get("created_by", ""),
            "last_edited_by": provenance.get("last_edited_by", ""),
        },
        "document": document,
        "extents": extents,
        "inventory": inventory,
        "flags": flags,
        "sources": {
            "revit_distance_limits": AUTODESK_EXTENTS_URL,
            "rhino_inside_revit_tolerances": RIR_GUIDE_URL,
        },
        "validation_basis": (
            "openNURBS via rhino3dm; closed/open labels may differ from Rhino Check "
            "and are not a Revit import result"
        ),
    }


def _sum_inventory(inventory: dict, field: str, types: set[str] | None = None) -> int:
    total = 0
    for name, row in inventory["by_type"].items():
        if types is not None and name not in types:
            continue
        total += int(row.get(field, 0))
    return total


def _flags(document, extents, inventory) -> list[dict[str, str]]:
    flags: list[dict[str, str]] = []
    unit = document["units"]
    if unit in _UNSET_UNITS:
        flags.append({
            "severity": "error",
            "id": "units_unset",
            "message": "The model has no units, so lengths cannot be compared with Revit's published limits.",
        })

    max_mm = extents["max_distance_from_origin_mm"]
    if max_mm is not None and max_mm > MAX_DISTANCE_FROM_ORIGIN_MM:
        flags.append({
            "severity": "warning",
            "id": "far_from_origin",
            "message": (
                f"Model geometry reaches {units.length_str(extents['max_distance_from_origin'], unit)} "
                f"from the world origin, which is beyond Autodesk's 10-mile (16 km) distance limit."
            ),
        })
    diag_mm = extents["diagonal_mm"]
    if diag_mm is not None and diag_mm > MAX_TOTAL_EXTENT_MM:
        flags.append({
            "severity": "warning",
            "id": "large_extent",
            "message": (
                f"The model bounding-box diagonal is {units.length_str(extents['diagonal'], unit)}, "
                "which is beyond Autodesk's 20-mile (32 km) modelling work-plane."
            ),
        })

    abs_tol = document["absolute_tolerance"]
    rec = document["recommended_absolute_tolerance"]
    if abs_tol is not None and rec is not None and unit not in _UNSET_UNITS:
        if abs_tol > rec * (1.0 + 1e-9):
            flags.append({
                "severity": "warning",
                "id": "tolerance_coarser_than_guide",
                "message": (
                    f"Absolute tolerance {units.length_str(abs_tol, unit)} is coarser than the "
                    f"Rhino.Inside.Revit guide value of {units.length_str(rec, unit)} "
                    f"({document['recommended_source']})."
                ),
            })

    if extents["object_count_unmeasured"] and inventory["model_objects"]:
        flags.append({
            "severity": "info",
            "id": "extents_unmeasured",
            "message": (
                f"{extents['object_count_unmeasured']} of {inventory['model_objects']} "
                "model objects had no usable bounding box and were left out of the extents."
            ),
        })

    open_solids = _sum_inventory(inventory, "open", {"Brep", "Extrusion"})
    if open_solids:
        flags.append({
            "severity": "info",
            "id": "open_solids",
            "message": (
                f"{open_solids} open Brep or Extrusion object(s) (openNURBS IsSolid is false). "
                "This is a file inventory, not a Revit import result."
            ),
        })
    open_meshes = _sum_inventory(inventory, "open", {"Mesh"})
    if open_meshes:
        flags.append({
            "severity": "info",
            "id": "open_meshes",
            "message": (
                f"{open_meshes} open mesh(es) by the same edge-count definition as 3dm-inspect 0.2.1. "
                "This is a file inventory, not a Revit import result."
            ),
        })
    closed_solids = _sum_inventory(inventory, "closed", {"Brep", "Extrusion"})
    if inventory["model_objects"] and closed_solids == 0:
        flags.append({
            "severity": "info",
            "id": "no_closed_solids",
            "message": (
                "No closed Brep or Extrusion (openNURBS IsSolid) among the model objects. "
                "This is a file inventory, not a Revit import result."
            ),
        })
    return flags


def inspect_path(path: str) -> dict[str, Any]:
    from pathlib import Path

    p = Path(path)
    if p.is_dir():
        raise ReadError(f"{COMMAND}: '{path}' is a folder; this command reads one .3dm file.")
    if p.suffix.lower() != ".3dm":
        raise ReadError(f"{COMMAND}: '{path}' is not a .3dm file.")
    if not p.is_file():
        raise ReadError(f"{COMMAND}: '{path}' was not found or is not a file.")
    model = _rh.read_model(rhino3dm, str(p))
    if model is None:
        raise ReadError(f"{COMMAND}: could not read '{path}'.")
    return inspect_model(model, str(p))


def render_text(report: dict[str, Any]) -> str:
    unit = report["document"]["units"]
    doc = report["document"]
    ext = report["extents"]
    inv = report["inventory"]
    file_info = report["file"]
    lines = [
        f"{COMMAND} {report['tool_version']} (rhino3dm {report['rhino3dm_version']})",
        "",
        f"File: {report['path']}",
    ]
    rh = file_info.get("rhino_version")
    av = file_info.get("archive_version")
    if rh is not None and av is not None:
        lines.append(f"Format: Rhino {rh} (archive version {av}).")
    elif av is not None:
        lines.append(f"Format: archive version {av}.")
    created = file_info.get("created_by") or ""
    edited = file_info.get("last_edited_by") or ""
    if created:
        lines.append(f"Created by: {created}")
    if edited:
        lines.append(f"Last edited by: {edited}")
    lines.append(f"Units: {units.unit_display(unit)}")
    if doc["absolute_tolerance"] is not None:
        tol_line = f"Absolute tolerance: {units.length_str(doc['absolute_tolerance'], unit)}"
        if doc["recommended_absolute_tolerance"] is not None:
            tol_line += (
                f" (Rhino.Inside.Revit guide: "
                f"{units.length_str(doc['recommended_absolute_tolerance'], unit)}, "
                f"{doc['recommended_source']})"
            )
        lines.append(tol_line)
    if doc["angle_tolerance_degrees"] is not None:
        lines.append(f"Angle tolerance: {units.degrees_str(doc['angle_tolerance_degrees'])}")
    lines.append("")
    lines.append("Extents (model objects only):")
    if ext["bbox_min"] is None:
        lines.append("  No measurable bounding box.")
    else:
        lo = ", ".join(units.decimal_str(v) for v in ext["bbox_min"])
        hi = ", ".join(units.decimal_str(v) for v in ext["bbox_max"])
        lines.append(f"  Bounding box: ({lo}) to ({hi}) {units.unit_display(unit)}")
        lines.append(
            f"  Farthest from origin: {units.length_str(ext['max_distance_from_origin'], unit)} "
            f"(Autodesk limit: 10 miles)"
        )
        lines.append(
            f"  Diagonal: {units.length_str(ext['diagonal'], unit)} "
            f"(Autodesk limit: 20 miles)"
        )
    if ext["object_count_unmeasured"]:
        lines.append(
            f"  Unmeasured objects: {ext['object_count_unmeasured']} of {inv['model_objects']}"
        )
    lines.append("")
    lines.append(
        f"Inventory: {inv['model_objects']} model object(s), "
        f"{inv['block_definition_objects']} block-definition object(s), "
        f"{inv['block_definitions']} block definition(s), "
        f"{inv['layers']} layer(s), {inv['named_views']} named view(s)."
    )
    if inv["by_type"]:
        for name, row in inv["by_type"].items():
            if "closed" in row:
                lines.append(
                    f"  {name}: {row['count']} "
                    f"({row['closed']} closed, {row['open']} open"
                    + (f", {row['unclassified']} unclassified" if row["unclassified"] else "")
                    + ")"
                )
            else:
                lines.append(f"  {name}: {row['count']}")
    else:
        lines.append("  (no model objects)")
    lines.append("")
    if report["flags"]:
        lines.append("Flags:")
        for flag in report["flags"]:
            lines.append(f"  {flag['severity']}  {flag['id']}  {flag['message']}")
    else:
        lines.append("Flags: none.")
    lines.append("")
    lines.append(
        "This report reads the .3dm only. It does not run Rhino or Revit. "
        "Closed/open labels use openNURBS (via rhino3dm) or, for meshes, the same "
        "edge-count definition as 3dm-inspect 0.2.1. They can differ from Rhino's "
        "Check command and from what Revit accepts on import. For short-curve and "
        "validity checks, run 3dm-inspect --profile revit."
    )
    return "\n".join(lines) + "\n"


def _unsupported(exc: BaseException) -> str:
    version = getattr(rhino3dm, "__version__", "unknown")
    detail = " ".join(str(exc).split())
    return (
        f"{COMMAND}: could not read model data with rhino3dm {version} "
        f"({type(exc).__name__}: {detail}). Please report this."
    )


_FAIL_RANK = {"error": 2, "warning": 1, "info": 0}


def _failed(flags: list[dict[str, str]], fail_on: str) -> bool:
    if fail_on == "never":
        return False
    threshold = _FAIL_RANK[fail_on]
    return any(_FAIL_RANK[f["severity"]] >= threshold for f in flags)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog=COMMAND,
        description=(
            "Inventory a Rhino .3dm before a handover to Revit: units, extents, "
            "closed vs open solids and meshes, and published distance/tolerance flags. "
            "Reads the file only; does not run Rhino or Revit."
        ),
        epilog=(
            "exit codes:\n"
            "  0  The file was read and no flag met --fail-on.\n"
            "  1  The file was read and one or more flags met --fail-on.\n"
            "  2  Usage error, or the file could not be read.\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("model", nargs="?", help="Path to a .3dm file.")
    parser.add_argument("--json", action="store_true", help="Write the report as JSON.")
    parser.add_argument(
        "--fail-on",
        choices=("error", "warning", "never"),
        default="error",
        help="Which flags make the command exit 1 (default: error).",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print the command and rhino3dm versions and exit.",
    )
    args = parser.parse_args(argv)
    if args.version:
        print(f"{COMMAND} {__version__} (rhino3dm {RHINO3DM_VERSION})")
        return 0
    if not args.model:
        parser.error("a .3dm file is required")
    try:
        report = inspect_path(args.model)
    except (ReadError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:
        print(_unsupported(exc), file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        sys.stdout.write(render_text(report))
    return 1 if _failed(report["flags"], args.fail_on) else 0


def entry() -> None:
    sys.exit(main())
