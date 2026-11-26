"""Write tests/data/inventory_v<major>.3dm for the single-model report tests.

Synthetic model (no client or third-party data) with fixed object IDs, so the
3dm-layers / 3dm-tags / 3dm-duplicates output is the same on every run:
five layers (one hidden, one locked, one nested, one empty), document user
text, object user strings, two identical points and one line.

Run under rhino3dm 8.x to write inventory_v8.3dm and under 9.x to write
inventory_v9.3dm (the current archive version of the installed rhino3dm):

    python scripts/make_inventory_fixture.py
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import rhino3dm as r

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_fixtures import add_layer, set_object_id, set_string  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"
NS = uuid.UUID("6f1d3c52-0d0b-4c55-9a43-2b1f5e0c7a10")


def oid(name: str) -> uuid.UUID:
    return uuid.uuid5(NS, name)


def set_layer_flag(layer, new: str, old: str, value: bool) -> None:
    setattr(layer, new if hasattr(layer, new) else old, value)


def build() -> r.File3dm:
    m = r.File3dm()
    set_string(m, "project", "Synthetic handoff")
    set_string(m, "issue", "P01")
    specs = [("Walls", None, True, False), ("Grid", None, False, False),
             ("Locked", None, True, True), ("Empty", None, True, False)]
    idx = {}
    for name, parent, visible, locked in specs:
        layer = r.Layer()
        layer.Name = name
        layer.Id = oid("layer:" + name)
        set_layer_flag(layer, "IsVisible", "Visible", visible)
        set_layer_flag(layer, "IsLocked", "Locked", locked)
        idx[name] = add_layer(m, layer)
    child = r.Layer()
    child.Name = "Doors"
    child.Id = oid("layer:Doors")
    child.ParentLayerId = oid("layer:Walls")
    idx["Doors"] = add_layer(m, child)

    def attrs(name, layer, strings=()):
        a = r.ObjectAttributes()
        a.Name = name
        a.LayerIndex = idx[layer]
        set_object_id(a, oid("obj:" + name))
        for k, v in strings:
            a.SetUserString(k, v)
        return a

    m.Objects.AddPoint(r.Point3d(1, 2, 3), attrs("P1", "Walls", [("mark", "W1")]))
    m.Objects.AddPoint(r.Point3d(1, 2, 3), attrs("P2", "Grid"))
    m.Objects.AddLine(r.Point3d(0, 0, 0), r.Point3d(1000, 0, 0), attrs("L1", "Doors", [("fire", "30"), ("mark", "D1")]))
    m.Objects.AddPoint(r.Point3d(5, 5, 5), attrs("P3", "Locked"))
    return m


def main() -> int:
    major = int(r.__version__.split(".")[0])
    out = DATA / f"inventory_v{major}.3dm"
    DATA.mkdir(parents=True, exist_ok=True)
    if not build().Write(str(out), 0):  # 0 = current archive version of this rhino3dm
        print("write failed", file=sys.stderr)
        return 1
    print(f"wrote {out} (archive version {r.File3dm.ReadArchiveVersion(str(out))})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
