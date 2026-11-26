"""Read a .3dm into a plain, comparable snapshot."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import rhino3dm

from . import _rh


class ReadError(Exception):
    """A file could not be read. The message is user-facing."""


def is_block_definition_object(obj) -> bool:
    """True for geometry stored inside a block definition.

    rhino3dm lists that geometry in File3dm.Objects with attribute mode
    InstanceDefinitionObject; it is not a model object (Rhino does not count it).
    """
    mode = getattr(getattr(obj, "Attributes", None), "Mode", None)
    return mode is not None and mode == rhino3dm.ObjectMode.InstanceDefinitionObject


def _unit_name(unit_system) -> str:
    raw = getattr(unit_system, "name", str(unit_system).split(".")[-1])
    return re.sub(r"(?<!^)(?=[A-Z])", " ", raw).lower()


def geometry_hash(geom) -> str | None:
    """SHA-256 of the openNURBS serialization of a geometry object.

    Only the serialized bytes are hashed (not the archive or library version
    stamps), so the same geometry read by the same rhino3dm version always gives
    the same hash. A different Rhino version may serialize equal geometry
    differently; that shows up as a geometry change with an unchanged bounding box.
    """
    if geom is None:
        return None
    try:
        enc = geom.Encode()
    except Exception:
        return None
    data = enc.get("data") if isinstance(enc, dict) else None
    payload = data if isinstance(data, str) else json.dumps(enc, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _bbox(geom) -> tuple[float, float, float, float, float, float] | None:
    if geom is None:
        return None
    try:
        bb = _rh.bbox(geom)
    except Exception:
        return None
    if bb is None or not bb.IsValid:
        return None
    return (bb.Min.X, bb.Min.Y, bb.Min.Z, bb.Max.X, bb.Max.Y, bb.Max.Z)


def _user_strings(obj) -> dict[str, str]:
    try:
        pairs = obj.GetUserStrings()
    except Exception:
        return {}
    return {str(k): str(v) for k, v in pairs}


@dataclass(frozen=True)
class LayerRec:
    id: str
    name: str
    full_path: str
    color: tuple[int, int, int, int]
    visible: bool
    locked: bool

    def fields(self) -> dict[str, Any]:
        return {"full_path": self.full_path, "color": list(self.color),
                "visible": self.visible, "locked": self.locked}


@dataclass(frozen=True)
class ObjectRec:
    id: str
    type: str
    layer: str | None
    name: str
    user_text: tuple[tuple[str, str], ...]
    geometry_hash: str | None
    bbox: tuple[float, ...] | None
    block_definition: bool = False  # geometry inside a block definition, not a model object

    def fields(self) -> dict[str, Any]:
        return {"type": self.type, "layer": self.layer, "name": self.name,
                "user_text": dict(self.user_text), "geometry": self.geometry_hash}


@dataclass
class Snapshot:
    path: str
    settings: dict[str, Any]
    document_text: dict[str, str]
    layers: dict[str, LayerRec] = field(default_factory=dict)
    objects: dict[str, ObjectRec] = field(default_factory=dict)
    # Archive provenance (v0.1.1): archive_version, rhino_version, created_by,
    # last_edited_by, newer_than_reader.
    archive: dict[str, Any] = field(default_factory=dict)


def read_model(path: str) -> rhino3dm.File3dm:
    p = Path(path)
    if not p.exists():
        raise ReadError(f"'{path}': the file does not exist. Check the path.")
    if p.is_dir():
        raise ReadError(f"'{path}': it is a folder, not a file. Pass a .3dm file.")
    try:
        with open(p, "rb") as fh:
            head = fh.read(32)
    except PermissionError:
        raise ReadError(f"'{path}': permission denied. Check the file permissions.") from None
    except OSError as exc:
        raise ReadError(f"'{path}': {exc.strerror or 'the file could not be opened'}. Check the path.") from None
    if not head:
        raise ReadError(f"'{path}': the file is empty (0 bytes). Check that the export completed.")
    model = _rh.read_model(rhino3dm, str(p))
    if model is None:
        raise ReadError(f"'{path}': the file is not a valid 3DM (or is truncated). Check that it opens in Rhino.")

    return model


def load_snapshot(path: str) -> Snapshot:
    model = read_model(path)
    s = model.Settings
    settings = {
        "units": _unit_name(s.ModelUnitSystem),
        "absolute_tolerance": float(s.ModelAbsoluteTolerance),
        "angle_tolerance_degrees": round(float(s.ModelAngleToleranceDegrees), 9),
    }
    doc_text: dict[str, str] = dict(_rh.document_strings(model))

    snap = Snapshot(path=str(path), settings=settings, document_text=doc_text,
                    archive=_rh.archive_provenance(rhino3dm, str(path), model))
    index_to_path: dict[int, str] = {}
    for i in range(len(model.Layers)):
        layer = model.Layers[i]
        full = layer.FullPath or layer.Name or ""
        index_to_path[i] = full
        c = tuple(int(x) for x in layer.Color)
        snap.layers[str(layer.Id)] = LayerRec(str(layer.Id), layer.Name or "", full, c,
                                              _rh.layer_visible(layer), _rh.layer_locked(layer))
    for obj in model.Objects:
        geom = obj.Geometry
        attrs = obj.Attributes
        oid = _rh.object_id(attrs)
        snap.objects[oid] = ObjectRec(
            id=oid,
            type=_rh.geometry_type_name(geom),
            layer=index_to_path.get(attrs.LayerIndex),
            name=attrs.Name or "",
            user_text=tuple(sorted(_user_strings(attrs).items())),
            geometry_hash=geometry_hash(geom),
            bbox=_bbox(geom),
            block_definition=is_block_definition_object(obj),
        )
    return snap
