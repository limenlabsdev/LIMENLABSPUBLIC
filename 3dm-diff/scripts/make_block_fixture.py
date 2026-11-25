"""Write tests/data/block_v8.3dm and block_v8_edited.3dm for the block-definition tests.

Synthetic model (no client or third-party data): one block definition holding
one line on layer "InsideBlockOnly" and one placed instance on layer "Blocks".
The edited file is the same file with the definition line's end point moved
in place, so the definition object keeps its ID.

rhino3dm 9.x returns a copy from File3dmObject.Geometry, so an in-place edit
of block-definition geometry is not saved; run this under rhino3dm 8.x:

    python scripts/make_block_fixture.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import rhino3dm as r

sys.path.insert(0, str(Path(__file__).resolve().parent))
from make_fixtures import add_layer, instance_reference  # noqa: E402

DATA = Path(__file__).resolve().parents[1] / "tests" / "data"


def main() -> int:
    if not hasattr(r, "InstanceReference"):
        print("make_block_fixture.py: run under rhino3dm 8.x (9.x cannot edit block geometry in place)",
              file=sys.stderr)
        return 2
    m = r.File3dm()
    blocks, inside = r.Layer(), r.Layer()
    blocks.Name, inside.Name = "Blocks", "InsideBlockOnly"
    placed, inner = r.ObjectAttributes(), r.ObjectAttributes()
    placed.LayerIndex = add_layer(m, blocks)
    inner.LayerIndex = add_layer(m, inside)
    curve = r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(1000, 0, 0))
    idx = m.InstanceDefinitions.Add("ExampleBlock", "", "", "", r.Point3d(0, 0, 0), (curve,), (inner,))
    m.Objects.Add(instance_reference(m.InstanceDefinitions[idx].Id, r.Transform.Translation(5000, 0, 0)), placed)
    one = DATA / "block_v8.3dm"
    assert m.Write(str(one), 8)
    m = r.File3dm.Read(str(one))
    for o in m.Objects:
        if o.Attributes.Mode == r.ObjectMode.InstanceDefinitionObject:
            assert o.Geometry.SetEndPoint(r.Point3d(2000, 0, 0))
    assert m.Write(str(DATA / "block_v8_edited.3dm"), 8)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
