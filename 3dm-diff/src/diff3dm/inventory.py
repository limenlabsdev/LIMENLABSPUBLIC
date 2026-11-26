"""Single-model JSON reports for Rhino handoffs."""

import argparse
from collections import Counter, defaultdict
import json
import sys

from . import _rh
from .snapshot import ReadError, geometry_hash, read_model


def layers(model):
    counts = Counter(obj.Attributes.LayerIndex for obj in model.Objects)
    rows = []
    for layer in model.Layers:
        rows.append({"id": str(layer.Id), "index": layer.Index, "path": layer.FullPath or layer.Name,
                     "objects": counts.pop(layer.Index, 0), "visible": _rh.layer_visible(layer), "locked": _rh.layer_locked(layer)})
    for index, count in sorted(counts.items()):
        rows.append({"id": None, "index": index, "path": None, "objects": count,
                     "visible": None, "locked": None})
    return rows


def tags(model):
    document = dict(_rh.document_strings(model))
    objects = []
    for obj in model.Objects:
        attrs = obj.Attributes
        values = dict(attrs.GetUserStrings() or ())
        if values:
            objects.append({"id": _rh.object_id(attrs), "name": attrs.Name or "", "values": values})
    return {"document": document, "objects": objects}


def duplicates(model):
    buckets = defaultdict(list)
    unreadable = []
    for obj in model.Objects:
        oid = _rh.object_id(obj.Attributes)
        digest = geometry_hash(obj.Geometry)
        if digest is None:
            unreadable.append(oid)
        else:
            buckets[digest].append(oid)
    return {"groups": [{"sha256": digest, "object_ids": sorted(ids)}
                       for digest, ids in sorted(buckets.items()) if len(ids) > 1],
            "unhashed_object_ids": sorted(unreadable)}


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
    return run(layers, "Count object-table entries on each Rhino layer, including empty layers.", "3dm-layers")


def tags_cli():
    return run(tags, "Export document user text and object attribute user strings.", "3dm-tags")


def duplicates_cli():
    return run(duplicates, "Find object IDs with identical serialized geometry.", "3dm-duplicates")
