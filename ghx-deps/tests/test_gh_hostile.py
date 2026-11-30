"""Hostile and malformed binary .gh input.

Every case must end in a controlled 'not read' (exit 2 from the CLI) or, where
stated, a warning; never a traceback, a hang or a partial pass. Fixtures are
built here from bytes; none comes from a real file.
"""

import json
import os
import struct
import time
import tracemalloc
import zlib

import pytest

import ghbin_writer as W
from ghxdeps.ghio_binary import GhBinaryError, Limits, parse_gh_bytes, read_gh_tree

MIB = 1024 * 1024


def _valid_body():
    return (W.chunk_header("Root", 1, 1) + W.item_header("ArchiveVersion", 80) + struct.pack("<3i", 0, 2, 2)
            + W.chunk_header("Definition", 1, 0) + W.item_header("Name", 10) + W.string("x" * 400))


def _nested(depth):
    return b"".join(W.chunk_header("C", 0, 1) for _ in range(depth)) + W.chunk_header("C", 0, 0)


def _zlib_wrapped():
    return zlib.compress(_valid_body())


CASES = {
    "random bytes": os.urandom(4096),
    "truncated deflate": W.deflate(_valid_body() + os.urandom(3000))[:-200],
    "zlib-wrapped instead of raw": _zlib_wrapped(),
    "inflated stream cut short": W.deflate(_valid_body()[:-50]),
    "unknown type code 99": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("X", 99) + bytes(32)),
    "negative item count": W.deflate(W.string("Root") + W.i32(-1) + W.i32(-5) + W.i32(0) + bytes(64)),
    "huge chunk count": W.deflate(W.chunk_header("Root", 0, 2_000_000_000) + bytes(64)),
    "count times minimum size exceeds data": W.deflate(W.chunk_header("Root", 1000, 0) + bytes(500)),
    "string length 2^31": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("S", 10)
                                    + W.length7(2**31 - 1) + bytes(64)),
    "string longer than data": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("S", 10)
                                         + W.length7(5000) + bytes(64)),
    "6-byte length": W.deflate(b"\xff\xff\xff\xff\xff\x01" + bytes(64)),
    "nesting depth 1000": W.deflate(_nested(1000)),
    "byte array longer than data": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("B", 20)
                                             + W.i32(100_000_000) + bytes(64)),
    "negative byte array length": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("B", 20)
                                            + W.i32(-1) + bytes(64)),
    "double array longer than data": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("D", 21)
                                               + W.i32(100) + bytes(64)),
    "fixed value cut short": W.deflate(W.chunk_header("Root", 1, 0) + W.item_header("G", 9) + bytes(5)),
    "root not named Root": W.deflate(W.chunk_header("Document", 0, 1) + W.chunk_header("Definition", 0, 0)),
    "no Definition chunk": W.deflate(W.chunk_header("Root", 0, 1) + W.chunk_header("Other", 0, 0)),
    "deflate of nothing": W.deflate(b""),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_hostile_file_is_not_read(run, tmp_path, name):
    p = tmp_path / "hostile.gh"
    p.write_bytes(CASES[name])
    t = time.perf_counter()
    code, out, err = run(p, "--format", "json")
    assert time.perf_counter() - t < 2.0
    assert code == 2
    assert "Traceback" not in err
    doc = json.loads(out)
    assert doc["files"] == []
    (e,) = doc["errors"]
    assert set(e) == {"path", "message"}
    assert "Save As" in e["message"] or "not a Grasshopper definition" in e["message"]


def test_empty_file_is_not_read(run, tmp_path):
    p = tmp_path / "empty.gh"
    p.write_bytes(b"")
    code, out, err = run(p, "--format", "json")
    assert code == 2 and "Traceback" not in err
    assert "the file is empty" in json.loads(out)["errors"][0]["message"]


def test_directory_named_gh_is_not_read(run, tmp_path):
    from ghxdeps.manifest import GhxError, read_manifest
    d = tmp_path / "folder.gh"
    d.mkdir()
    with pytest.raises(GhxError, match="is a folder"):
        read_manifest(d)
    code, _, err = run(d)
    assert code == 2 and "Traceback" not in err


def test_error_message_does_not_echo_file_content(run, tmp_path):
    marker = "SECRET-MARKER-TEXT"
    p = tmp_path / "x.gh"
    p.write_bytes(W.deflate(W.chunk_header("Root", 1, 0) + W.item_header(marker, 99) + bytes(32)))
    code, out, err = run(p)
    assert code == 2 and marker not in out and marker not in err
    assert "unknown item type code 99" in out


def test_messages_name_the_problem():
    def reason(raw, **kw):
        with pytest.raises(GhBinaryError) as exc:
            parse_gh_bytes(raw, limits=Limits(**kw))
        return str(exc.value)
    assert "not a raw-deflate stream" in reason(CASES["zlib-wrapped instead of raw"])
    assert "truncated" in reason(CASES["truncated deflate"])
    assert "nested more than 64 levels" in reason(CASES["nesting depth 1000"])
    assert "unknown item type code 99" in reason(CASES["unknown type code 99"])
    assert "does not fit" in reason(CASES["count times minimum size exceeds data"])
    assert "invalid string length" in reason(CASES["6-byte length"])
    assert "more than 3 items and chunks" in reason(W.deflate(_nested(5)), max_total_nodes=3)
    assert "over the reader's limit of 10" in reason(W.deflate(W.chunk_header("R", 11, 0) + bytes(200)),
                                                     max_items_per_chunk=10)


def test_trailing_compressed_bytes_only_warn():
    root, warnings = parse_gh_bytes(W.deflate(_valid_body()) + b"\x00\x01\x02")
    assert root.get("name") == "Root"
    assert warnings == ["3 byte(s) after the end of the compressed stream were ignored."]


def test_file_size_limit_is_checked_before_reading(tmp_path):
    p = tmp_path / "big.gh"
    p.write_bytes(W.deflate(_valid_body()) + bytes(5000))
    with pytest.raises(GhBinaryError, match="over the reader's limit of 1000"):
        read_gh_tree(p, limits=Limits(max_file_bytes=1000))


def test_decompression_bomb_stops_at_the_limit():
    bomb = W.deflate(bytes(64 * MIB))           # about 64 KiB compressed
    limit = 4 * MIB
    tracemalloc.start()
    try:
        t = time.perf_counter()
        with pytest.raises(GhBinaryError, match="inflates to more than"):
            parse_gh_bytes(bomb, limits=Limits(max_inflated_bytes=limit))
        elapsed = time.perf_counter() - t
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert elapsed < 2.0
    assert peak < limit + 16 * MIB, peak


def test_default_limits_stop_a_large_bomb():
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    zeros = bytes(MIB)
    bomb = b"".join(c.compress(zeros) for _ in range(300)) + c.flush()   # 300 MiB inflated
    with pytest.raises(GhBinaryError, match="inflates to more than 268435456 bytes"):
        parse_gh_bytes(bomb)
