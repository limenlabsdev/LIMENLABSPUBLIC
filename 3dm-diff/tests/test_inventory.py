from pathlib import Path

import rhino3dm as r

from diff3dm.inventory import duplicates, layers, tags
from diff3dm.snapshot import read_model
from make_fixtures import instance_reference, set_string  # scripts/ is on sys.path (conftest.py)

DATA = Path(__file__).parent / "data"


def test_saved_model_reports(tmp_path):
    model = r.File3dm()
    set_string(model, "issue", "P01")
    for name in ("Walls", "Grid", "Empty"):
        layer = r.Layer()
        layer.Name = name
        model.Layers.Add(layer)
    ids = []
    for index in (0, 1):
        attrs = r.ObjectAttributes()
        attrs.LayerIndex = index
        attrs.Name = "A" if index == 0 else "B"
        if index == 1:
            attrs.SetUserString("mark", "LB")
        ids.append(str(model.Objects.AddPoint(r.Point3d(1, 2, 3), attrs)))
    model.Objects.AddPoint(r.Point3d(2, 2, 3))
    path = tmp_path / "handoff.3dm"
    assert model.Write(str(path), 8)
    saved = read_model(str(path))
    counts = {row["path"]: row["objects"] for row in layers(saved)}
    assert counts["Grid"] == 1 and counts["Empty"] == 0 and sum(counts.values()) == 3
    assert tags(saved) == {"document": {"issue": "P01"},
                           "objects": [{"id": ids[1], "name": "B", "values": {"mark": "LB"}}]}
    result = duplicates(saved)
    assert result["unhashed_object_ids"] == []
    assert [g["object_ids"] for g in result["groups"]] == [sorted(ids)]

def test_unresolved_layer_index_is_counted():
    from types import SimpleNamespace

    orphan = SimpleNamespace(Attributes=SimpleNamespace(LayerIndex=-1))
    assert layers(SimpleNamespace(Objects=[orphan], Layers=[])) == [
        {"id": None, "index": -1, "path": None, "objects": 1, "visible": None, "locked": None,
         "block_definition_objects": 0}
    ]


def test_layers_count_excludes_block_definition_geometry(tmp_path):
    # rhino3dm lists block-definition geometry in File3dm.Objects; it is not a model object
    model = r.File3dm()
    for name in ("Blocks", "InsideBlockOnly"):
        layer = r.Layer()
        layer.Name = name
        model.Layers.Add(layer)
    placed, inner = r.ObjectAttributes(), r.ObjectAttributes()
    placed.LayerIndex, inner.LayerIndex = 0, 1
    curve = r.LineCurve(r.Point3d(0, 0, 0), r.Point3d(1, 0, 0))
    idx = model.InstanceDefinitions.Add("ExampleBlock", "", "", "", r.Point3d(0, 0, 0), (curve,), (inner,))
    model.Objects.Add(instance_reference(model.InstanceDefinitions[idx].Id, r.Transform.Translation(0, 0, 0)), placed)
    path = tmp_path / "block.3dm"
    assert model.Write(str(path), 8)
    rows = {row["path"]: row for row in layers(read_model(str(path)))}
    assert (rows["Blocks"]["objects"], rows["Blocks"]["block_definition_objects"]) == (1, 0)
    assert (rows["InsideBlockOnly"]["objects"], rows["InsideBlockOnly"]["block_definition_objects"]) == (0, 1)


def _named_view_fixture(tmp_path):
    """Build the named-view model, or fall back to the committed rhino3dm 8 copy.

    rhino3dm 9.2.0b2 exposes ViewportInfo.DefaultTop as a property and gives
    ViewInfo.Viewport no setter, so the model cannot be built there; reading works.
    """
    def default(name):
        attr = getattr(r.ViewportInfo, name)
        return attr() if callable(attr) else attr

    try:
        model = r.File3dm()
        plan = r.ViewInfo()
        plan.Name = "Roof plan"
        plan.Viewport = default("DefaultTop")
        model.Views.Add(plan)
        from diff3dm.inventory import named_views
        assert named_views(model) == []
        model.NamedViews.Add(plan)
        view = r.ViewInfo()
        view.Name = "Entrance"
        view.Viewport = default("DefaultPerspective")
        assert view.Viewport.ChangeToPerspectiveProjection(10, True, 50)
        model.NamedViews.Add(view)
    except (AttributeError, TypeError):
        return DATA / "named_views_v8.3dm"
    path = tmp_path / "cameras.3dm"
    assert model.Write(str(path), 8)
    return path


def test_named_views_only_in_archive_order(tmp_path):
    from diff3dm.inventory import named_views

    rows = named_views(read_model(str(_named_view_fixture(tmp_path))))
    assert [(row["name"], row["projection"]) for row in rows] == [
        ("Roof plan", "parallel"), ("Entrance", "perspective")]
    assert rows[0]["camera_location"] == [0, 0, 100]
    assert rows[0]["camera_up"] == [0, 1, 0]
    assert rows[0]["camera_direction"] == [0, 0, -1]


def test_committed_named_view_fixture_reads():
    from diff3dm.inventory import named_views

    rows = named_views(read_model(str(DATA / "named_views_v8.3dm")))
    assert [row["name"] for row in rows] == ["Roof plan", "Entrance"]
