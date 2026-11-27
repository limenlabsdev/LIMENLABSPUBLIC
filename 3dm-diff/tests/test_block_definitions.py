"""Geometry stored inside a block definition is not counted as model objects.

rhino3dm lists block-definition geometry in File3dm.Objects (attribute mode
InstanceDefinitionObject). It is still compared, but counted separately.
"""
import json
from pathlib import Path

import rhino3dm as r
import pytest

from diff3dm.snapshot import load_snapshot
from make_fixtures import add_layer, instance_reference, is_instance_reference  # scripts/ is on sys.path

DATA = Path(__file__).resolve().parent / "data"


def _block_model(path, placed=1, curve_end=1000):
    m = r.File3dm()
    layer = r.Layer()
    layer.Name = "Blocks"
    li = add_layer(m, layer)
    other = r.Layer()
    other.Name = "InsideBlockOnly"
    oi = add_layer(m, other)
    attrs = r.ObjectAttributes()
    attrs.LayerIndex = li
    inner = r.ObjectAttributes()
    inner.LayerIndex = oi
    curve = r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(curve_end, 0, 0))
    idx = m.InstanceDefinitions.Add("ExampleBlock", "", "", "", r.Point3d(0, 0, 0), (curve,), (inner,))
    idef = m.InstanceDefinitions[idx]
    for k in range(placed):
        m.Objects.Add(instance_reference(idef.Id, r.Transform.Translation(5000 * (k + 1), 0, 0)), attrs)
    assert m.Write(str(path), 8)
    return path


@pytest.fixture()
def blocks(tmp_path):
    one = _block_model(tmp_path / "block1.3dm")
    # same file content, then one more placed instance: definition geometry keeps its ID
    m = r.File3dm.Read(str(one))
    ref = next(o for o in m.Objects if is_instance_reference(o.Geometry))
    m.Objects.Add(instance_reference(ref.Geometry.ParentIdefId, r.Transform.Translation(9000, 0, 0)),
                  ref.Attributes)
    two = tmp_path / "block2.3dm"
    assert m.Write(str(two), 8)
    return one, two


# Same file, definition curve edited in place (same object ID). Committed, written by
# scripts/make_block_fixture.py under rhino3dm 8.x: 9.x returns a copy from
# File3dmObject.Geometry, so the in-place edit cannot be made there.
EDITED_PAIR = (DATA / "block_v8.3dm", DATA / "block_v8_edited.3dm")


def test_snapshot_marks_block_definition_geometry(blocks):
    snap = load_snapshot(str(blocks[0]))
    assert sorted(o.block_definition for o in snap.objects.values()) == [False, True]


def test_identical_files_count_definition_geometry_separately(blocks, run):
    code, out, _ = run(blocks[0], blocks[0])
    assert code == 0
    assert out.splitlines()[0].startswith("No differences. 1 object")  # model objects only
    assert "Block definitions: 1 object unchanged." in out


def test_json_summary_has_separate_block_definition_counts(blocks, run):
    code, out, _ = run(blocks[0], blocks[1], "--format", "json")
    doc = json.loads(out)
    s = doc["summary"]
    assert s["objects_added"] == 1 and s["objects_unchanged"] == 1
    assert s["block_definition_objects_unchanged"] == 1
    assert s["block_definition_objects_added"] == 0
    assert s["block_definition_objects_removed"] == 0
    assert s["block_definition_objects_changed"] == 0
    assert [o["block_definition"] for o in doc["objects"]["added"]] == [False]


def test_edited_block_definition_is_reported_but_not_as_a_model_object(run):
    code, out, _ = run(*EDITED_PAIR, "--format", "json")
    doc = json.loads(out)
    s = doc["summary"]
    assert s["objects_changed"] == 0 and s["objects_unchanged"] == 1
    assert s["block_definition_objects_changed"] == 1
    assert [c["block_definition"] for c in doc["objects"]["changed"]] == [True]
    code, md, _ = run(*EDITED_PAIR)
    assert "Block definitions: 0 added, 0 removed, 1 changed, 0 unchanged." in md
    assert "| changed (block definition) |" in md


def test_textconv_marks_block_definition_geometry(blocks, run):
    code, out, _ = run("--textconv", blocks[0])
    lines = [ln for ln in out.splitlines() if ln.startswith("object ")]
    assert sum(ln.endswith(" block_definition") for ln in lines) == 1


def test_placed_block_has_the_same_type_name_on_every_version(blocks):
    snap = load_snapshot(str(blocks[0]))
    types = sorted(o.type for o in snap.objects.values())
    assert types == ["InstanceReference", "LineCurve"]
