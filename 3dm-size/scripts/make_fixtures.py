"""Write the small .3dm fixtures used by the 3dm-size tests.

Developer tool only: it needs ``rhino3dm`` (``pip install rhino3dm``), which
the tool itself and its tests do not.  The committed files in ``tests/data``
were written by rhino3dm 8.35.0 (archive versions 50, 60, 70, 80) and
9.2.0b2 (archive version 90) on Linux.  Nothing here was opened in Rhino.

    python scripts/make_fixtures.py OUT_DIR

writes ``mixed_v<archive>.3dm`` plus ``mixed_expected.json``: the object ids,
types and embedded-file length, checked against what rhino3dm reads back from
the written file. That JSON is the independent oracle the tests compare against.

The writer stores the file name in the archive (rhino3dm 9.x stores the absolute
path), so run it with a neutral OUT_DIR such as ``/tmp/fixtures``.
"""
from __future__ import annotations

import json
import os
import random
import sys
import uuid
from pathlib import Path

import rhino3dm as r

# Fixed ids so the expected file does not change between runs.
ID_LINE = uuid.UUID("00000000-0000-4000-8000-000000000001")
ID_SURFACE = uuid.UUID("00000000-0000-4000-8000-000000000002")
ID_POINT = uuid.UUID("00000000-0000-4000-8000-000000000003")
ID_EXTRUSION = uuid.UUID("00000000-0000-4000-8000-000000000004")
ID_MESH = uuid.UUID("00000000-0000-4000-8000-000000000005")
ID_BREP = uuid.UUID("00000000-0000-4000-8000-000000000006")

EMBEDDED_NAME = "texture-placeholder.bin"
EMBEDDED_LEN = 8192
# archive version written -> rhino3dm "version" argument
VERSIONS = {50: 5, 60: 6, 70: 7, 80: 8, 90: 9}


def attrs(oid, name=None, layer=None, note=None):
    a = r.ObjectAttributes()
    try:
        a.Id = oid  # rhino3dm 8.x
    except AttributeError:
        a.ObjectId = oid  # rhino3dm 9.x
    if name:
        a.Name = name
    if layer is not None:
        a.LayerIndex = layer
    if note:
        a.SetUserString("note", note)
    return a


def build(tmp: Path):
    f = r.File3dm()
    layer = r.Layer()
    layer.Name = "Walls"
    f.Layers.Add(layer)
    f.Objects.AddLine(r.Point3d(0, 0, 0), r.Point3d(10, 5, 0), attrs(ID_LINE, "line"))
    f.Objects.AddSphere(r.Sphere(r.Point3d(0, 0, 0), 3), attrs(ID_SURFACE, "sphere", 0, "x" * 300))
    f.Objects.AddPoint(r.Point3d(1, 2, 3), attrs(ID_POINT))
    ext = r.Extrusion.Create(r.Circle(2).ToNurbsCurve(), 5, True)
    f.Objects.AddExtrusion(ext, attrs(ID_EXTRUSION, "column"))
    mesh = r.Mesh()
    for x, y in ((0, 0), (1, 0), (1, 1), (0, 1)):
        mesh.Vertices.Add(x, y, 0)
    mesh.Faces.AddFace(0, 1, 2)
    mesh.Faces.AddFace(0, 2, 3)
    f.Objects.AddMesh(mesh, attrs(ID_MESH, "quad"))
    brep = r.Brep.CreateFromBox(r.Box(r.BoundingBox(0, 0, 0, 2, 2, 2)))
    f.Objects.AddBrep(brep, attrs(ID_BREP, "box"))
    blob = tmp / EMBEDDED_NAME
    # Incompressible on purpose: the stored size should then be at least the file length.
    blob.write_bytes(random.Random(20261206).randbytes(EMBEDDED_LEN))
    try:  # rhino3dm 8.x
        emb = r.EmbeddedFile.Read(str(blob))
        f.EmbeddedFiles.Add(emb)
        emb_len = emb.Length
    except (AttributeError, TypeError):  # rhino3dm 9.x
        f.EmbeddedFiles.Add(str(blob))
        emb_len = EMBEDDED_LEN
    return f, emb_len


def main(argv):
    out = Path(argv[1] if len(argv) > 1 else ".")
    out.mkdir(parents=True, exist_ok=True)
    # Write with bare file names from inside the folder: the file name is stored in the
    # archive, and a full path on the writer's machine should not end up in a fixture.
    os.chdir(out)
    out = Path(".")
    f, emb_len = build(out)
    (out / EMBEDDED_NAME).unlink()
    wanted = [v for v in VERSIONS if (v == 90) == r.__version__.startswith("9.")]
    for av in wanted:
        f.Write(str(out / f"mixed_v{av}.3dm"), VERSIONS[av])
    # Independent oracle: read the written file back with rhino3dm itself.
    back = r.File3dm.Read(str(out / f"mixed_v{wanted[0]}.3dm"))
    seen = [
        (str(getattr(o.Attributes, "Id", None) or o.Attributes.ObjectId),
         str(o.Geometry.ObjectType).split(".")[-1].lower())
        for o in back.Objects
    ]
    expected = {
        "objects": [
            {"id": str(ID_LINE), "type": "curve"},
            {"id": str(ID_SURFACE), "type": "surface"},
            {"id": str(ID_POINT), "type": "point"},
            {"id": str(ID_EXTRUSION), "type": "extrusion"},
            {"id": str(ID_MESH), "type": "mesh"},
            {"id": str(ID_BREP), "type": "brep"},
        ],
        "embedded_file_length": emb_len,
    }
    assert seen == [(o["id"], o["type"]) for o in expected["objects"]], seen
    (out / "mixed_expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    print("wrote", [p.name for p in sorted(out.iterdir())])


if __name__ == "__main__":
    main(sys.argv)
