"""Guard: rhino3dm calls whose shape differs between 8.x and 9.x go through _rh.py.

Fails if a module under src/ other than _rh.py uses one of the API forms below
directly. A line that is known to be safe can be allowed with a trailing
"# compat: ok" comment. Keep this file identical in inspect3dm and 3dm-diff.
"""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
RAW_API = {
    "Layer.Visible/Locked (9.x: IsVisible/IsLocked; use _rh.layer_visible/layer_locked)":
        re.compile(r"\.(Visible|Locked)\b"),
    "ObjectAttributes.Id (9.x: ObjectId; use _rh.object_id)":
        re.compile(r"\b(attrs|attributes|Attributes)\.Id\b"),
    "len()/indexing of File3dm.Strings (9.x: Count/GetKey/GetValue; use _rh.document_strings)":
        re.compile(r"len\([^)]*\bStrings\s*\)|\bStrings\s*\["),
    "bare GetBoundingBox() (removed in 9.x; use _rh.bbox)":
        re.compile(r"\bGetBoundingBox\(\s*\)"),
    "type(geom).__name__ (block instances are InstanceReferenceGeometry in 9.x; use _rh.geometry_type_name)":
        re.compile(r"\btype\(geom\)\.__name__"),
}


def raw_api_uses(text: str, name: str = "<text>") -> list[str]:
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        code = line.split("#", 1)[0]
        if "# compat: ok" in line:
            continue
        for what, pattern in RAW_API.items():
            if pattern.search(code):
                hits.append(f"{name}:{number}: {what}: {line.strip()}")
    return hits


def test_no_raw_8x_api_outside_shim():
    hits = []
    for path in sorted(SRC.rglob("*.py")):
        if path.name != "_rh.py":
            hits += raw_api_uses(path.read_text(encoding="utf-8"), str(path.relative_to(SRC)))
    assert not hits, "raw rhino3dm 8.x API outside _rh.py:\n" + "\n".join(hits)


def test_guard_detects_each_form():
    samples = ["v = layer.Visible", "x = obj.Layer.Locked", "oid = str(attrs.Id)",
               "oid = obj.Attributes.Id", "n = len(model.Strings)", "k, v = model.Strings[i]",
               "bb = geom.GetBoundingBox()"]
    for sample in samples:
        assert raw_api_uses(sample), sample
    ok = ["layer.IsVisible", "str(layer.Id)", "_rh.object_id(attrs)", "geom.GetBoundingBox(True)",
          "x = layer.Visible  # compat: ok", "# layer.Visible in a comment"]
    for sample in ok:
        assert not raw_api_uses(sample), sample
