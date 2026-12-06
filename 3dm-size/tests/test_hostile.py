"""Truncated, hostile and oversized input: errors are reported, never tracebacks."""
import json
import random
import struct
import sys
import tracemalloc
import uuid

import pytest

from conftest import (DATA, TC_COMMENT, TC_OBJECT, TC_PROPERTIES, TC_USER, TC_USER_RECORD,
                      TC_USER_UUID, archive, header, lchunk, minimal, object_record, schunk,
                      table, user_entry, userdata_chunk)
from size3dm.archive import SizeError, scan
from size3dm.cli import main

RDK = "16592d58-4a2f-401d-bf5e-3b87741c1b1b"


def test_synthetic_archive_is_read(write):
    ids = [str(uuid.uuid4()) for _ in range(3)]
    p = write(minimal([object_record(4, i) for i in ids], [user_entry(RDK, b"z" * 1000)]))
    r = scan(p).to_dict()
    assert r["errors"] == [] and r["objects"]["count"] == 3
    assert {o["id"] for o in r["objects"]["top"]} == set(ids)
    # id chunk (12-byte head + 16-byte id + 37 + 4 CRC) plus record chunk (12 + 1000)
    assert r["user_data"]["plugin_records"] == [
        {"id": RDK, "name": "Render Development Kit (RDK) plug-in", "records": 1, "bytes": 69 + 1012}
    ]


@pytest.mark.parametrize("data", [b"", b"hello", b"3D Geometry File Format", bytes(100), b"PK\x03\x04" + bytes(200)])
def test_not_a_3dm_file(write, data):
    with pytest.raises(SizeError):
        scan(write(data))


def test_cli_exit_codes_for_unusable_files(write, capsys):
    assert main([str(write(b"hello"))]) == 2
    err = capsys.readouterr().err
    assert "not a Rhino .3dm" in err and "Traceback" not in err


def test_old_archive_versions_are_refused_not_guessed(write):
    with pytest.raises(SizeError, match="not supported"):
        scan(write(header(4) + b"\0" * 64))


def test_newer_archive_version_is_noted(write):
    r = scan(write(minimal(version=100))).to_dict()
    assert any("newer" in n and "100" in n for n in r["notes"])
    assert r["errors"] == []


def test_length_beyond_end_of_file(write):
    data = archive([lchunk(TC_COMMENT, b"c"), table(TC_PROPERTIES)], eof=False)
    data += struct.pack("<Iq", TC_OBJECT, 10_000)
    r = scan(write(data)).to_dict()
    assert r["errors"] and "offset" in r["errors"][0]
    assert [s["name"] for s in r["sections"]][:3] == ["header", "start section", "properties"]
    assert r["accounted_bytes"] < r["file_bytes"]


def test_negative_length_is_an_error(write):
    data = archive([lchunk(TC_COMMENT, b"c")], eof=False) + struct.pack("<Iq", TC_OBJECT, -5)
    r = scan(write(data)).to_dict()
    assert r["errors"] and "negative length" in r["errors"][0]


def test_record_overrunning_its_table_is_an_error(write):
    bad = struct.pack("<Iq", 0x20008070, 5000) + b"\0" * 10
    data = archive([lchunk(TC_COMMENT, b"c"), lchunk(TC_OBJECT, bad)])
    r = scan(write(data)).to_dict()
    assert r["errors"]
    assert any(s["name"] == "object" for s in r["sections"])
    assert main([str(write(data, "b.3dm"))]) == 1


def test_trailing_bytes_after_end_marker_are_noted(write):
    r = scan(write(minimal() + b"T" * 500)).to_dict()
    assert r["sections"][-1]["name"] == "after end of file"
    assert r["sections"][-1]["bytes"] == 500
    assert any("500" in n for n in r["notes"])
    assert r["accounted_bytes"] == r["file_bytes"]


def test_end_marker_size_mismatch_is_noted(write):
    data = bytearray(minimal())
    struct.pack_into("<Q", data, len(data) - 8, len(data) + 99)
    r = scan(write(bytes(data))).to_dict()
    assert any("end-of-file" in n for n in r["notes"])


def test_missing_end_marker_is_an_error(write):
    r = scan(write(minimal()[:-20])).to_dict()
    assert r["errors"]


def test_malformed_userdata_still_counts_bytes(write):
    bad = lchunk(0x00027FFD, b"\x22" + b"\0" * 5)
    p = write(minimal([object_record(4, geom_ud=[bad])]))
    r = scan(p).to_dict()
    assert r["errors"] == []
    assert r["objects"]["parts"]["geometry_user_data"] == len(bad)
    assert r["user_data"]["object_user_data"][0]["application_id"] is None


def test_userdata_on_geometry_and_attributes_is_split(write):
    a, b = userdata_chunk(RDK, b"a" * 100), userdata_chunk(RDK, b"b" * 400)
    r = scan(write(minimal([object_record(32, geom_ud=[a], attrs_ud=[b])]))).to_dict()
    parts = r["objects"]["parts"]
    assert parts["geometry_user_data"] == len(a) and parts["attributes_user_data"] > len(b)
    ud = r["user_data"]["object_user_data"]
    assert ud[0]["application_id"] == RDK and ud[0]["chunks"] == 2
    assert r["objects"]["by_type"][0]["type"] == "mesh"


def test_history_chunk_is_its_own_part(write):
    r = scan(write(minimal([object_record(16, history=b"h" * 300)]))).to_dict()
    assert r["objects"]["parts"]["history"] == 12 + 300 + 4
    assert sum(r["objects"]["parts"].values()) == r["objects"]["record_bytes"]


def test_unknown_object_type_is_named_by_value(write):
    r = scan(write(minimal([object_record(0x7000_0000)]))).to_dict()
    assert r["objects"]["by_type"][0]["type"] == "type 0x70000000"


def test_many_objects(write):
    n = 20_000
    p = write(minimal([object_record(1, layer=i % 7) for i in range(n)]))
    r = scan(p, top=5).to_dict()
    assert r["objects"]["count"] == n and len(r["objects"]["top"]) == 5


def test_group_count_is_capped(write):
    n = 12_000
    entries = [user_entry(str(uuid.UUID(int=i + 1)), b"p" * 10) for i in range(n)]
    r = scan(write(minimal(user=entries))).to_dict()
    groups = r["user_data"]["plugin_records"]
    assert len(groups) <= 10_001
    assert sum(g["records"] for g in groups) == n
    assert groups[-1]["id"] is None and "other" in groups[-1]["name"]


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="sparse files are only relied on on Linux")
def test_huge_record_is_not_read(tmp_path):
    size = 6 * 1024**3
    head = header(80) + lchunk(TC_COMMENT, b"c")
    start = len(head)
    ut = lchunk(TC_USER_UUID, uuid.UUID(RDK).bytes_le + b"\0" * 37)
    rec_hdr = struct.pack("<Iq", TC_USER_RECORD, size)
    user_hdr = struct.pack("<Iq", TC_USER, len(ut) + len(rec_hdr) + size + 12)
    p = tmp_path / "huge.3dm"
    with open(p, "wb") as f:
        f.write(head + user_hdr + ut + rec_hdr)
        pos = f.tell() + size
        f.truncate(pos)
        f.seek(pos)
        f.write(schunk(0xFFFFFFFF, 0))
        f.write(struct.pack("<Iq", 0x7FFF, 8) + struct.pack("<Q", pos + 12 + 20))
    tracemalloc.start()
    r = scan(p).to_dict()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert peak < 8 * 1024 * 1024
    assert r["errors"] == []
    assert r["user_data"]["plugin_records"][0]["bytes"] > size
    assert r["accounted_bytes"] == r["file_bytes"]


def test_truncation_at_every_step_never_raises(tmp_path):
    data = (DATA / "mixed_v80.3dm").read_bytes()
    p = tmp_path / "cut.3dm"
    for n in list(range(0, 400, 7)) + list(range(400, len(data), 211)):
        p.write_bytes(data[:n])
        try:
            r = scan(p).to_dict()
        except SizeError:
            continue
        assert r["accounted_bytes"] <= r["file_bytes"]
        json.dumps(r)


def test_seeded_mutation_fuzz_never_raises(tmp_path):
    rng = random.Random(20261206)
    data = (DATA / "mixed_v90.3dm").read_bytes()
    p = tmp_path / "fuzz.3dm"
    for i in range(1500):
        b = bytearray(data)
        for _ in range(rng.choice((1, 1, 2, 5, 20))):
            b[rng.randrange(len(b))] = rng.randrange(256)
        if i % 5 == 0:
            del b[rng.randrange(len(b)):]
        p.write_bytes(bytes(b))
        try:
            r = scan(p).to_dict()
        except SizeError:
            continue
        assert r["accounted_bytes"] <= r["file_bytes"]
        assert len(r["errors"]) <= 20
        json.dumps(r)
