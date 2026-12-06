"""3dm-size on real files written by rhino3dm (archive versions 50-90)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import DATA, OPENNURBS4_ID, RDK_ID
import size3dm
from size3dm.archive import scan


def d(path, top=10):
    return scan(path, top=top).to_dict()


def test_every_byte_is_accounted_for(mixed):
    r = d(mixed)
    assert r["schema"] == "3dm-size/1"
    assert r["file_bytes"] == mixed.stat().st_size
    assert r["errors"] == []
    assert sum(s["bytes"] for s in r["sections"]) == r["file_bytes"] == r["accounted_bytes"]
    assert r["sections"][0] == {"name": "header", "offset": 0, "bytes": 32,
                                "percent": pytest.approx(100 * 32 / r["file_bytes"], abs=0.01)}
    offsets = [s["offset"] for s in r["sections"]]
    assert offsets == sorted(offsets)


def test_archive_version_matches_file(mixed):
    assert d(mixed)["archive_version"] == int(mixed.stem.split("_v")[1])


def test_sections_are_named_in_file_order(mixed):
    names = [s["name"] for s in d(mixed)["sections"]]
    assert names[:3] == ["header", "start section", "properties"]
    for n in ("settings", "bitmap", "material", "layer", "object", "history", "user"):
        assert n in names
    assert names[-1] == "end of file"


def test_object_records_match_rhino3dm_oracle(mixed, expected):
    r = d(mixed, top=100)
    got = [(o["id"], o["type"]) for o in sorted(r["objects"]["top"], key=lambda o: o["offset"])]
    assert got == [(o["id"], o["type"]) for o in expected["objects"]]
    assert r["objects"]["count"] == len(expected["objects"])
    by_type = {t["type"]: t["count"] for t in r["objects"]["by_type"]}
    assert by_type == {"curve": 1, "surface": 1, "point": 1, "extrusion": 1, "mesh": 1, "brep": 1}


def test_object_parts_add_up_to_the_record_bytes(mixed):
    o = d(mixed)["objects"]
    assert sum(o["parts"].values()) == o["record_bytes"]
    assert sum(t["bytes"] for t in o["by_type"]) == o["record_bytes"]
    assert o["parts"]["geometry"] > 0 and o["parts"]["attributes"] > 0


def test_embedded_file_shows_up_under_the_rdk_user_record(mixed, expected):
    r = d(mixed)
    users = r["user_data"]["plugin_records"]
    biggest = max(users, key=lambda u: u["bytes"])
    assert biggest["id"] == RDK_ID
    assert "Render Development Kit" in biggest["name"]
    assert biggest["bytes"] >= expected["embedded_file_length"]
    user_section = next(s for s in r["sections"] if s["name"] == "user")
    assert user_section["bytes"] >= biggest["bytes"]
    # table head (12) + every plug-in entry + end-of-table marker (12)
    assert sum(u["bytes"] for u in users) == user_section["bytes"] - 24
    assert user_section["percent"] > 30


def test_user_string_userdata_is_counted_per_application(mixed):
    r = d(mixed, top=100)
    sphere = next(o for o in r["objects"]["top"] if o["id"].endswith("0002"))
    assert sphere["parts"]["attributes_user_data"] >= 300
    assert sphere["layer_index"] == 0
    apps = {a["application_id"]: a for a in r["user_data"]["object_user_data"]}
    assert OPENNURBS4_ID in apps
    assert "openNURBS" in apps[OPENNURBS4_ID]["name"]
    assert apps[OPENNURBS4_ID]["bytes"] >= 300


def test_top_is_sorted_and_limited(mixed):
    top = d(mixed, top=3)["objects"]["top"]
    assert len(top) == 3
    assert [o["bytes"] for o in top] == sorted((o["bytes"] for o in top), reverse=True)
    assert d(mixed, top=0)["objects"]["top"] == []
    assert len(d(mixed, top=100)["objects"]["top"]) == 6


def test_properties_children_are_listed(mixed):
    props = next(s for s in d(mixed)["sections"] if s["name"] == "properties")
    assert props["children"]
    assert sum(c["bytes"] for c in props["children"]) <= props["bytes"]


def test_json_is_deterministic(mixed):
    a = json.dumps(d(mixed), sort_keys=True)
    b = json.dumps(d(mixed), sort_keys=True)
    assert a == b


def test_stdlib_only_and_offline():
    code = (
        "import sys, socket\n"
        "def boom(*a, **k): raise RuntimeError('network')\n"
        "socket.socket = boom\n"
        "import size3dm.cli as c\n"
        f"rc = c.main([r'{DATA / 'mixed_v80.3dm'}', '--format', 'json'])\n"
        "assert 'rhino3dm' not in sys.modules\n"
        "sys.exit(rc)\n"
    )
    src = str(Path(size3dm.__file__).resolve().parent.parent)
    env = dict(os.environ, PYTHONPATH=src)
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["schema"] == "3dm-size/1"
