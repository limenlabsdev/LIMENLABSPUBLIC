"""3dm-duplicates and 3dm-tags with geometry stored inside block definitions.

rhino3dm lists block-definition geometry in File3dm.Objects (attribute mode
InstanceDefinitionObject). It cannot be selected in the model, so it must not be
grouped with model objects as a duplicate, and its user strings are marked.
"""
import rhino3dm as r

from diff3dm.inventory import duplicates, tags
from diff3dm.snapshot import read_model
from make_fixtures import add_layer, instance_reference  # scripts/ is on sys.path (conftest.py)


def _line():
    return r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(10, 0, 0))


def _model(tmp_path, definitions=2, model_copies=1):
    """`definitions` blocks that each hold the same line, `model_copies` identical model lines,
    and one placed instance of the first block."""
    m = r.File3dm()
    layer = r.Layer()
    layer.Name = "Default"
    li = add_layer(m, layer)
    ids = {"definition": [], "model": []}
    for k in range(definitions):
        inner = r.ObjectAttributes()
        inner.LayerIndex = li
        inner.Name = "defcurve"
        inner.SetUserString("k", "inside-definition")
        m.InstanceDefinitions.Add(f"Block{k}", "", "", "", r.Point3d(0, 0, 0), (_line(),), (inner,))
    for _ in range(model_copies):
        attrs = r.ObjectAttributes()
        attrs.LayerIndex = li
        attrs.Name = "modelcurve"
        attrs.SetUserString("k", "model")
        ids["model"].append(str(m.Objects.AddCurve(_line(), attrs)))
    placed = r.ObjectAttributes()
    placed.LayerIndex = li
    m.Objects.Add(instance_reference(m.InstanceDefinitions[0].Id, r.Transform.Translation(50, 0, 0)), placed)
    path = tmp_path / "blocks.3dm"
    assert m.Write(str(path), 8)
    model = read_model(str(path))
    from diff3dm.snapshot import is_block_definition_object
    from diff3dm import _rh
    ids["definition"] = sorted(_rh.object_id(o.Attributes) for o in model.Objects if is_block_definition_object(o))
    assert len(ids["definition"]) == definitions
    return model, ids


def test_duplicates_never_groups_definition_geometry_with_a_model_object(tmp_path):
    model, ids = _model(tmp_path, definitions=1, model_copies=1)
    result = duplicates(model)
    assert result["groups"] == []
    assert result["block_definition_objects_skipped"] == 1


def test_duplicates_ignores_definition_geometry_shared_between_blocks(tmp_path):
    # the false positive seen on a 50-definition model: one "duplicate" group of definition objects
    model, ids = _model(tmp_path, definitions=3, model_copies=1)
    result = duplicates(model)
    assert result["groups"] == []
    assert result["unhashed_object_ids"] == []
    assert result["block_definition_objects_skipped"] == 3


def test_duplicates_still_groups_model_objects_next_to_blocks(tmp_path):
    model, ids = _model(tmp_path, definitions=2, model_copies=2)
    result = duplicates(model)
    assert [g["object_ids"] for g in result["groups"]] == [sorted(ids["model"])]
    assert result["block_definition_objects_skipped"] == 2


def test_tags_marks_definition_geometry(tmp_path):
    model, ids = _model(tmp_path, definitions=1, model_copies=1)
    rows = {row["id"]: row for row in tags(model)["objects"]}
    assert rows[ids["definition"][0]] == {"id": ids["definition"][0], "name": "defcurve",
                                          "values": {"k": "inside-definition"}, "block_definition": True}
    # model objects keep the 1.0 row shape (no new key), so existing output is unchanged
    assert rows[ids["model"][0]] == {"id": ids["model"][0], "name": "modelcurve", "values": {"k": "model"}}
