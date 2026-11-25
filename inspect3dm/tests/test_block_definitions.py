"""Geometry stored inside a block definition is not a model object.

rhino3dm lists block-definition geometry in File3dm.Objects (attribute mode
InstanceDefinitionObject). Rhino's own object count does not include it.
"""
import json

import rhino3dm as r
import pytest

from make_fixtures import add_layer, instance_reference  # scripts/ is on sys.path (conftest.py)


def _block_model(path, placed=1):
    m = r.File3dm()
    layer = r.Layer()
    layer.Name = "Blocks"
    li = add_layer(m, layer)
    attrs = r.ObjectAttributes()
    attrs.LayerIndex = li
    curve = r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(1000, 0, 0))
    idx = m.InstanceDefinitions.Add("ExampleBlock", "", "", "", r.Point3d(0, 0, 0), (curve,), (attrs,))
    idef = m.InstanceDefinitions[idx]
    for k in range(placed):
        m.Objects.Add(instance_reference(idef.Id, r.Transform.Translation(5000 * (k + 1), 0, 0)), attrs)
    assert m.Write(str(path), 8)
    return path


@pytest.fixture()
def block_file(tmp_path):
    return _block_model(tmp_path / "block.3dm")


def test_json_counts_exclude_block_definition_geometry(block_file, run_cli):
    code, out, _ = run_cli(block_file, "--format", "json")
    f = json.loads(out)["files"][0]
    assert f["object_count"] == 1
    assert f["block_definition_objects"] == 1


def test_json_key_is_zero_without_blocks(fx, run_cli):
    code, out, _ = run_cli(fx["clean.3dm"], "--format", "json")
    f = json.loads(out)["files"][0]
    assert f["block_definition_objects"] == 0


def test_markdown_reports_block_definition_geometry_on_its_own_line(block_file, run_cli):
    code, out, _ = run_cli(block_file)
    assert "1 object, 1 layer." in out
    assert "Block definitions contain 1 object (not counted above; rules still check it)." in out


def test_markdown_has_no_block_line_without_blocks(fx, run_cli):
    code, out, _ = run_cli(fx["clean.3dm"])
    assert "Block definitions" not in out


def test_rules_still_check_block_definition_geometry(tmp_path, run_cli):
    # unchanged behaviour: geometry inside a block keeps its layer in use
    path = _block_model(tmp_path / "def_only.3dm", placed=0)
    code, out, _ = run_cli(path, "--format", "json")
    f = json.loads(out)["files"][0]
    assert f["object_count"] == 0 and f["block_definition_objects"] == 1
    assert not [x for x in f["findings"] if x["rule"] == "empty_layer"]
