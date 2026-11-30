"""ghx-sliders reads saved Number Slider values from a GHX-layout fixture."""

import json
from pathlib import Path

from ghxdeps.sliders import SLIDER_TYPE, main
from make_fixtures import BOX, ghx

DATA = Path(__file__).resolve().parent / "data" / "number_sliders.ghx"


def test_real_layout_fixture(capsys):
    assert SLIDER_TYPE == "57da07bd-ecab-415d-9d86-af36d7073abc"
    assert main([str(DATA), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert len(rows) == 2
    first, second = rows
    assert first["nickname"] == "Width"
    assert first["id"] == "a1111111-0000-4000-8000-000000000001"
    assert (first["min"], first["value"], first["max"]) == ("-1", "0.10000000000000001", "2")
    assert second["nickname"] == "Height"
    assert second["id"] == "a1111111-0000-4000-8000-000000000002"
    assert (second["min"], second["value"], second["max"]) == ("0", "4.5", None)
    # Upper-case type GUID on the second slider still matches.
    assert first["id"] != second["id"]


def test_text_output(capsys):
    assert main([str(DATA)]) == 0
    out = capsys.readouterr().out
    assert "Width [a1111111-0000-4000-8000-000000000001] = 0.10000000000000001 (range -1 to 2)" in out
    assert "Height [a1111111-0000-4000-8000-000000000002] = 4.5 (range 0 to ?)" in out
    assert "Panel" not in out and "Note" not in out


def test_placeholder_guid_is_not_a_number_slider(tmp_path, capsys):
    # scripts/make_fixtures.py uses a made-up GUID for objects labelled Number Slider.
    path = tmp_path / "placeholders.ghx"
    path.write_text(ghx([], [("Number Slider", "aaaaaaaa-0000-4000-8000-000000000001"), BOX]), encoding="utf-8")
    assert main([str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == []
    assert main([str(path)]) == 0
    assert capsys.readouterr().out == "No number sliders on the top-level canvas.\n"


def test_binary_exits_2(fx, capsys):
    assert main([str(fx["binary.gh"])]) == 2
    err = capsys.readouterr().err.lower()
    assert "binary" in err or ".gh" in err
