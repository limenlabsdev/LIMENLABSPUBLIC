"""Single-model JSON reports for Rhino handoffs."""

import argparse
from collections import Counter, defaultdict
import json
import sys

from . import _rh
from .snapshot import ReadError, geometry_hash, is_block_definition_object, read_model


def layers(model):
    """One row per layer. "objects" counts model objects only; geometry stored
    inside block definitions is counted in "block_definition_objects"."""
    counts, definition_counts = Counter(), Counter()
    for obj in model.Objects:
        target = definition_counts if is_block_definition_object(obj) else counts
        target[obj.Attributes.LayerIndex] += 1
    rows = []
    for layer in model.Layers:
        rows.append({"id": str(layer.Id), "index": layer.Index, "path": layer.FullPath or layer.Name,
                     "objects": counts.pop(layer.Index, 0), "visible": _rh.layer_visible(layer), "locked": _rh.layer_locked(layer),
                     "block_definition_objects": definition_counts.pop(layer.Index, 0)})
    for index in sorted(set(counts) | set(definition_counts)):
        rows.append({"id": None, "index": index, "path": None, "objects": counts.get(index, 0),
                     "visible": None, "locked": None,
                     "block_definition_objects": definition_counts.get(index, 0)})
    return rows


def tags(model):
    """Document user text and tagged objects. Rows for geometry stored inside a block
    definition carry "block_definition": true; model-object rows are unchanged."""
    document = dict(_rh.document_strings(model))
    objects = []
    for obj in model.Objects:
        attrs = obj.Attributes
        values = dict(attrs.GetUserStrings() or ())
        if values:
            row = {"id": _rh.object_id(attrs), "name": attrs.Name or "", "values": values}
            if is_block_definition_object(obj):
                row["block_definition"] = True
            objects.append(row)
    return {"document": document, "objects": objects}


def duplicates(model):
    """Groups of model objects with identical serialized geometry. Geometry stored inside
    block definitions cannot be selected in the model, so it is never grouped; it is
    counted in "block_definition_objects_skipped"."""
    buckets = defaultdict(list)
    unreadable = []
    skipped = 0
    for obj in model.Objects:
        if is_block_definition_object(obj):
            skipped += 1
            continue
        oid = _rh.object_id(obj.Attributes)
        digest = geometry_hash(obj.Geometry)
        if digest is None:
            unreadable.append(oid)
        else:
            buckets[digest].append(oid)
    return {"groups": [{"sha256": digest, "object_ids": sorted(ids)}
                       for digest, ids in sorted(buckets.items()) if len(ids) > 1],
            "unhashed_object_ids": sorted(unreadable),
            "block_definition_objects_skipped": skipped}


def _unsupported(command, exc) -> str:
    """One-line message for an rhino3dm API this version of the tool does not handle."""
    import rhino3dm

    version = getattr(rhino3dm, "__version__", "unknown")
    detail = " ".join(str(exc).split())
    return (f"{command}: could not read model data with rhino3dm {version} "
            f"({type(exc).__name__}: {detail}). Please report this.")


def run(report, description, command):
    parser = argparse.ArgumentParser(prog=command, description=description)
    parser.add_argument("model")
    args = parser.parse_args()
    try:
        print(json.dumps(report(read_model(args.model)), indent=2))
    except (ReadError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except Exception as exc:  # unsupported rhino3dm API shape: one line, no traceback
        print(_unsupported(command, exc), file=sys.stderr)
        return 2
    return 0


def layers_cli():
    return run(layers, "Count model objects on each Rhino layer, including empty layers "
               "(geometry inside block definitions is counted separately).", "3dm-layers")


def tags_cli():
    return run(tags, "Export document user text and object attribute user strings.", "3dm-tags")


def duplicates_cli():
    return run(duplicates, "Find object IDs with identical serialized geometry "
               "(geometry inside block definitions is skipped and counted).", "3dm-duplicates")


def named_views(model):
    """Return saved named cameras in model order, including repeated names."""
    rows = []
    for view in model.NamedViews:
        vp = view.Viewport
        if vp.IsTwoPointPerspectiveProjection:
            projection = "two-point perspective"
        elif vp.IsPerspectiveProjection:
            projection = "perspective"
        elif vp.IsParallelProjection:
            projection = "parallel"
        else:
            projection = "unknown"
        rows.append({
            "name": view.Name,
            "projection": projection,
            "camera_location": [vp.CameraLocation.X, vp.CameraLocation.Y, vp.CameraLocation.Z],
            "camera_direction": [vp.CameraDirection.X, vp.CameraDirection.Y, vp.CameraDirection.Z],
            "camera_up": [vp.CameraUp.X, vp.CameraUp.Y, vp.CameraUp.Z],
        })
    return rows


def views_cli():
    return run(named_views, "Export saved Rhino named views and their camera frames as JSON.", "3dm-views")
