"""The .ghz/zip description reads the central directory with bounded memory.

ghx-deps walks the zip's central directory one record at a time instead of
loading it whole, stops counting after ``MAX_ENTRIES`` file entries, and keeps
only the ``MAX_LISTED`` names it reports. These tests pin that it (a) agrees
with the standard library's ``zipfile`` on ordinary archives and (b) never
needs the part of the directory past the cap.

All archives are built here with invented names and bytes.
"""

from __future__ import annotations

import io
import struct
import tracemalloc
import zipfile

import pytest

from ghxdeps import container
from ghxdeps.container import describe_zip


def reference(path):
    """What describe_zip reported when it used zipfile.infolist() (the earlier, unbounded 0.2.0 development behaviour)."""
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
    files = [i for i in infos if not i.is_dir()]
    capped = len(files) > container.MAX_ENTRIES
    files = files[:container.MAX_ENTRIES]
    req = [i.filename for i in files
           if i.filename.replace("\\", "/").rsplit("/", 1)[-1].lower() == "requirements.root"]
    names = sorted(container._clean(i.filename) for i in files)
    return {"format": "zip", "entry_count": len(files), "entry_count_capped": capped,
            "entries": names[:container.MAX_LISTED], "entries_truncated": len(names) > container.MAX_LISTED,
            "requirements_entry": container._clean(req[0]) if req else None,
            "requirements_parsed": False}


def build(path, names, comment=b"", prefix=b"", compression=zipfile.ZIP_STORED):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for n in names:
            zf.writestr(n, b"" if n.endswith("/") else b"synthetic " + n.encode("utf-8"))
        zf.comment = comment
    path.write_bytes(prefix + buf.getvalue())
    return path


def cd_bounds(data):
    """(offset, size) of the central directory in a non-zip64 archive with no comment."""
    eocd = data.rindex(b"PK\x05\x06")
    size, offset = struct.unpack("<II", data[eocd + 12:eocd + 20])
    return offset, size


CASES = {
    "plain": dict(names=["Document.root", "Requirements.root", "Thumbnail.png"]),
    "dirs_and_nesting": dict(names=["Fonts/", "doc/", "doc/REQUIREMENTS.ROOT", "doc/a.bin"]),
    "unicode_names": dict(names=["Entwürfe/Requirements.root", "図面.root", "café.png"]),
    "control_chars": dict(names=["evil\x1b[31m.root", "tab\tname"]),
    "archive_comment": dict(names=["a.root", "b.root"], comment=b"synthetic archive comment"),
    "prepended_bytes": dict(names=["Requirements.root"], prefix=b"#!/synthetic stub\n" * 4),
    "deflated": dict(names=["x/Requirements.root", "y.bin"], compression=zipfile.ZIP_DEFLATED),
    "empty": dict(names=[]),
    "only_dirs": dict(names=["a/", "b/"]),
    "two_requirements": dict(names=["z/Requirements.root", "a/requirements.root"]),
    "over_listed": dict(names=[f"part{i:04d}.bin" for i in range(250, 0, -1)]),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_agrees_with_zipfile_on_ordinary_archives(tmp_path, case):
    p = build(tmp_path / f"{case}.ghz", **CASES[case])
    assert describe_zip(p) == reference(p)


def test_agrees_with_zipfile_when_capped(tmp_path, monkeypatch):
    monkeypatch.setattr(container, "MAX_ENTRIES", 30)
    monkeypatch.setattr(container, "MAX_LISTED", 7)
    p = build(tmp_path / "many.ghz", [f"n{i:03d}/" if i % 5 == 0 else f"n{i:03d}.bin" for i in range(60, 0, -1)])
    got = describe_zip(p)
    assert got == reference(p)
    assert got["entry_count"] == 30 and got["entry_count_capped"] is True


def test_directory_past_the_cap_is_never_read(tmp_path, monkeypatch):
    """Corrupt every central-directory byte after the cap: the description still succeeds."""
    monkeypatch.setattr(container, "MAX_ENTRIES", 10)
    p = build(tmp_path / "big.ghz", [f"e{i:02d}.bin" for i in range(40)])
    data = bytearray(p.read_bytes())
    offset, size = cd_bounds(data)
    one = 46 + len("e00.bin")             # each record here: fixed header + 7-byte name, no extra/comment
    start = offset + one * 11             # entry 11 is the first one past the cap (needed to know it is capped)
    data[start:offset + size] = b"\xee" * (offset + size - start)
    p.write_bytes(bytes(data))
    with pytest.raises(zipfile.BadZipFile):
        zipfile.ZipFile(p)                # the standard library reads the whole directory and fails
    got = describe_zip(p)
    assert got["entry_count"] == 10 and got["entry_count_capped"] is True
    assert got["entries"] == [f"e{i:02d}.bin" for i in range(10)]


def test_peak_memory_does_not_grow_with_the_directory(tmp_path):
    names = [f"folder/{'x' * 180}/{i:06d}.bin" for i in range(20_000)]   # ~4 MiB central directory
    p = build(tmp_path / "wide.ghz", names)
    assert cd_bounds(p.read_bytes())[1] > 4_000_000
    tracemalloc.start()
    try:
        info = describe_zip(p)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert info["entry_count"] == 20_000
    assert peak < 1_000_000, f"peak {peak} bytes"


def test_zip64_end_record_is_followed(tmp_path):
    names = [f"{i:05d}" for i in range(65_540)]          # > 65535 entries forces the zip64 end record
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for n in names:
            zf.writestr(n, b"")
        zf.writestr("deep/Requirements.root", b"\x00")
    p = tmp_path / "z64.ghz"
    p.write_bytes(buf.getvalue())
    assert b"PK\x06\x06" in p.read_bytes()
    assert describe_zip(p) == reference(p)


def test_end_signature_inside_the_comment_is_not_mistaken_for_the_end_record(tmp_path):
    """A comment may hold any bytes; only an end record whose comment runs exactly to EOF counts."""
    p = build(tmp_path / "c.ghz", ["Requirements.root"], comment=b"synthetic PK\x05\x06 comment")
    assert describe_zip(p)["requirements_entry"] == "Requirements.root"


def test_prepended_bytes_with_stale_directory_offset(tmp_path):
    """Like zipfile, the directory is located from the end record and its size, not the stored offset."""
    p = build(tmp_path / "s.ghz", ["a.bin", "Requirements.root"])
    data = bytearray(p.read_bytes())
    eocd = data.rindex(b"PK\x05\x06")
    data[eocd + 16:eocd + 20] = struct.pack("<I", len(data) * 4)
    p.write_bytes(bytes(data))
    assert describe_zip(p) == reference(p)


@pytest.mark.parametrize("damage", ["no_end_record", "directory_size_past_start", "truncated_directory",
                                    "bad_record_signature", "declared_size_too_small"])
def test_damaged_directory_raises_badzipfile(tmp_path, damage):
    p = build(tmp_path / "d.ghz", ["a.bin", "b.bin", "c.bin"])
    data = bytearray(p.read_bytes())
    eocd = data.rindex(b"PK\x05\x06")
    offset, size = cd_bounds(data)
    if damage == "no_end_record":
        data[eocd:eocd + 4] = b"XXXX"
    elif damage == "directory_size_past_start":
        data[eocd + 12:eocd + 16] = struct.pack("<I", eocd + 100)
    elif damage == "truncated_directory":
        data = data[:offset + size // 2]             # no end record either
    elif damage == "bad_record_signature":
        data[offset + 46 + 5:offset + 46 + 9] = b"\xee" * 4
    elif damage == "declared_size_too_small":
        data[eocd + 12:eocd + 16] = struct.pack("<I", 10)
    p.write_bytes(bytes(data))
    with pytest.raises(zipfile.BadZipFile):
        describe_zip(p)


def test_declared_entry_count_is_not_trusted(tmp_path):
    """An end record claiming 65535 entries over a 1-entry directory: the records are counted, as zipfile does."""
    p = build(tmp_path / "liar.ghz", ["a.bin"])
    data = bytearray(p.read_bytes())
    eocd = data.rindex(b"PK\x05\x06")
    data[eocd + 8:eocd + 12] = struct.pack("<HH", 0xFFFF, 0xFFFF)
    p.write_bytes(bytes(data))
    assert describe_zip(p)["entry_count"] == 1


def test_does_not_use_zipfile_reader(tmp_path, monkeypatch):
    p = build(tmp_path / "x.ghz", ["Requirements.root"])
    def boom(*a, **k):
        raise AssertionError("zipfile.ZipFile must not be used to describe containers")
    monkeypatch.setattr(zipfile, "ZipFile", boom)
    assert describe_zip(p)["requirements_entry"] == "Requirements.root"
