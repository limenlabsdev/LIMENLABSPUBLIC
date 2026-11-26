"""3dm-layers / 3dm-tags / 3dm-duplicates on rhino3dm 8.x and 9.x.

tests/data/inventory_v8.3dm and inventory_v9.3dm are written by
scripts/make_inventory_fixture.py under rhino3dm 8.35.0 and 9.2.0b2 (fixed
object IDs). The golden JSON files are the commands' output on 8.35.0 before
the reports were routed through the compatibility shim; every reader must
reproduce them byte for byte, for a file written by either major.
inventory_layers.json was regenerated once when 3dm-layers gained the
"block_definition_objects" key (0 in every row: the fixture has no blocks), and
inventory_duplicates.json once when 3dm-duplicates gained the top-level
"block_definition_objects_skipped" key (0: same reason).
"""

from pathlib import Path
from types import SimpleNamespace as NS

import pytest
import rhino3dm

from diff3dm import inventory

DATA = Path(__file__).resolve().parent / "data"
COMMANDS = {"3dm-layers": inventory.layers_cli, "3dm-tags": inventory.tags_cli,
            "3dm-duplicates": inventory.duplicates_cli}


def _call(monkeypatch, capsys, command, model):
    monkeypatch.setattr("sys.argv", [command, str(model)])
    code = COMMANDS[command]()
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.mark.parametrize("fixture", ["inventory_v8.3dm", "inventory_v9.3dm"])
@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_report_matches_golden(monkeypatch, capsys, command, fixture):
    code, out, err = _call(monkeypatch, capsys, command, DATA / fixture)
    assert (code, err) == (0, "")
    golden = DATA / f"inventory_{command.removeprefix('3dm-')}.json"
    assert out == golden.read_text(encoding="utf-8")


class _Strings8:
    """8.x File3dmStringTable shape: len() and indexing give (key, value)."""

    def __init__(self, pairs):
        self._pairs = list(pairs)

    def __len__(self):
        return len(self._pairs)

    def __getitem__(self, i):
        return self._pairs[i]


class _Strings9:
    """9.x shape: Count/GetKey/GetValue, no len() or indexing."""

    def __init__(self, pairs):
        self._pairs = list(pairs)
        self.Count = len(self._pairs)

    def GetKey(self, i):
        return self._pairs[i][0]

    def GetValue(self, i):
        return self._pairs[i][1]


def _fake_model(major):
    if major == 8:
        layer = NS(Id="L0", Index=0, FullPath="Walls", Name="Walls", Visible=False, Locked=True)
        attrs = NS(Id="o1", LayerIndex=0, Name="A", GetUserStrings=lambda: (("mark", "W1"),))
        strings = _Strings8([("issue", "P01")])
    else:
        layer = NS(Id="L0", Index=0, FullPath="Walls", Name="Walls", IsVisible=False, IsLocked=True)
        attrs = NS(ObjectId="o1", LayerIndex=0, Name="A", GetUserStrings=lambda: [["mark", "W1"]])
        strings = _Strings9([("issue", "P01")])
    return NS(Layers=[layer], Objects=[NS(Attributes=attrs, Geometry=None)], Strings=strings)


@pytest.mark.parametrize("major", [8, 9])
def test_reports_on_both_api_shapes(major):
    model = _fake_model(major)
    assert inventory.layers(model) == [{"id": "L0", "index": 0, "path": "Walls", "objects": 1,
                                        "visible": False, "locked": True, "block_definition_objects": 0}]
    assert inventory.tags(model) == {"document": {"issue": "P01"},
                                     "objects": [{"id": "o1", "name": "A", "values": {"mark": "W1"}}]}
    assert inventory.duplicates(model) == {"groups": [], "unhashed_object_ids": ["o1"],
                                           "block_definition_objects_skipped": 0}


@pytest.mark.parametrize("major", [8, 9])
def test_layers_counts_block_definition_geometry_on_both_api_shapes(major):
    model = _fake_model(major)
    inner = NS(**vars(model.Objects[0].Attributes), Mode=rhino3dm.ObjectMode.InstanceDefinitionObject)
    model.Objects.append(NS(Attributes=inner, Geometry=None))
    assert inventory.layers(model) == [{"id": "L0", "index": 0, "path": "Walls", "objects": 1,
                                        "visible": False, "locked": True, "block_definition_objects": 1}]

class _Unsupported:
    """A model whose tables raise like an rhino3dm API that is not supported."""

    def __getattr__(self, name):
        raise AttributeError(f"'File3dm' object has no attribute '{name}'")


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_unsupported_api_is_one_stderr_line_and_exit_2(monkeypatch, capsys, command):
    monkeypatch.setattr(inventory, "read_model", lambda path: _Unsupported())
    code, out, err = _call(monkeypatch, capsys, command, DATA / "inventory_v8.3dm")
    assert code == 2 and out == ""
    lines = err.splitlines()
    assert len(lines) == 1 and err.endswith("\n")
    assert lines[0].startswith(f"{command}: could not read model data with rhino3dm ")
    assert "AttributeError" in lines[0] and "Traceback" not in err


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_read_errors_keep_their_message(monkeypatch, capsys, command, tmp_path):
    empty = tmp_path / "empty.3dm"
    empty.write_bytes(b"")
    code, out, err = _call(monkeypatch, capsys, command, empty)
    assert code == 2 and out == "" and "empty (0 bytes)" in err and len(err.splitlines()) == 1
