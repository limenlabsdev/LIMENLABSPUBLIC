"""Binary .gh reader: round trips through the test-only writer, value text, detection, warnings."""

import struct
import xml.etree.ElementTree as ET
from dataclasses import asdict

import pytest

import ghbin_writer as W
from ghxdeps import read_manifest
from ghxdeps.ghio_binary import READER, Limits, detect_format, parse_gh_bytes, read_gh_tree
from ghxdeps.manifest import read_definition

FIXTURES = ("core_only.ghx", "two_plugins.ghx", "scripts_clusters_paths.ghx")


def _same_manifest(a, b):
    da, db = asdict(a), asdict(b)
    for key in ("path", "source_format", "warnings"):
        da.pop(key), db.pop(key)
    return da == db


def _canon(el):
    """Element tree as nested tuples, ignoring whitespace-only text and comments."""
    if not isinstance(el.tag, str):
        return None
    if el.tag in ("items", "chunks") and el.get("count") == "0" and not len(el):
        return None   # Grasshopper omits empty lists; the synthetic .ghx writes them
    text = (el.text or "")
    if not text.strip():
        text = ""
    kids = [c for c in (_canon(c) for c in el) if c is not None]
    return (el.tag, tuple(sorted(el.attrib.items())), text, tuple(kids))


@pytest.mark.parametrize("name", FIXTURES)
def test_round_trip_manifest_matches_ghx(fx, tmp_path, name):
    gh = W.ghx_to_gh(fx[name], tmp_path / name.replace(".ghx", ".gh"))
    m_ghx, m_gh = read_manifest(fx[name]), read_manifest(gh)
    assert m_gh.source_format == "gh" and m_gh.warnings == []
    assert m_ghx.source_format == "ghx" and m_ghx.warnings == []
    assert _same_manifest(m_ghx, m_gh)


@pytest.mark.parametrize("name", FIXTURES)
def test_round_trip_tree_matches_ghx(fx, tmp_path, name):
    gh = W.ghx_to_gh(fx[name], tmp_path / "t.gh")
    root, warnings = read_gh_tree(gh)
    assert warnings == []
    assert _canon(root) == _canon(ET.parse(fx[name]).getroot())


def _one_item(code, el_xml):
    el = ET.fromstring(el_xml)
    body = W.chunk_header("Root", 1, 0) + W.item_header("V", code) + W.value(code, el)
    root, _ = parse_gh_bytes(W.deflate(body))
    return root.find("items/item")


@pytest.mark.parametrize("code, xml, text, children", [
    (1, "<i>true</i>", "true", None),
    (1, "<i>false</i>", "false", None),
    (2, "<i>200</i>", "200", None),
    (3, "<i>-42</i>", "-42", None),
    (4, "<i>-9000000000</i>", "-9000000000", None),
    (8, "<i>636616290728825953</i>", "636616290728825953", None),
    (6, "<i>100</i>", "100", None),
    (6, "<i>0.1</i>", "0.1", None),
    (6, "<i>0.00001</i>", "1E-05", None),
    (6, "<i>-0</i>", "0", None),
    (5, "<i>0.90312517</i>", "0.90312517", None),
    (5, "<i>20</i>", "20", None),
    (9, "<i>BBBBBBBB-0000-4000-8000-000000000001</i>", "bbbbbbbb-0000-4000-8000-000000000001", None),
    (10, "<i>MeshKit</i>", "MeshKit", None),
    (80, "<i><Major>1</Major><Minor>0</Minor><Revision>8</Revision></i>", "",
     [("Major", "1"), ("Minor", "0"), ("Revision", "8")]),
    (36, "<i><ARGB>100;150;0;0</ARGB></i>", "", [("ARGB", "100;150;0;0")]),
    (34, "<i><X>486</X><Y>65</Y><W>550</W><H>699</H></i>", "", [("X", "486"), ("Y", "65"), ("W", "550"), ("H", "699")]),
    (35, "<i><X>145</X><Y>37.5</Y><W>105</W><H>44</H></i>", "",
     [("X", "145"), ("Y", "37.5"), ("W", "105"), ("H", "44")]),
    (51, "<i><X>37.2420186805632</X><Y>0</Y><Z>-1.5</Z></i>", "", [("X", "37.2420186805632"), ("Y", "0"), ("Z", "-1.5")]),
])
def test_value_text_matches_ghx_forms(code, xml, text, children):
    it = _one_item(code, xml)
    assert it.get("type_code") == str(code)
    assert (it.text or "") == text
    if children is not None:
        assert [(c.tag, c.text) for c in it] == children


@pytest.mark.parametrize("code, tag", [(20, "stream"), (21, "stream"), (37, "bitmap")])
def test_arrays_keep_length_only(code, tag):
    it = _one_item(code, f'<i><{tag} length="5"/></i>')
    (child,) = list(it)
    assert child.tag == tag and child.get("length") == "5" and not child.text


def test_index_attribute_and_crlf_like_an_xml_reader():
    body = (W.chunk_header("Root", 2, 0) + W.item_header("ID", 9, index=3)
            + W.value(9, ET.fromstring("<i>00000000-0000-4000-8000-000000000001</i>"))
            + W.item_header("Code", 10) + W.string("a\r\nb\rc"))
    root, warnings = parse_gh_bytes(W.deflate(body))
    first, second = root.findall("items/item")
    assert first.get("index") == "3" and second.get("index") is None
    assert second.text == "a\nb\nc" and warnings == []


@pytest.mark.parametrize("head, suffix, expected", [
    (b"", ".gh", ""),
    (b"PK\x03\x04rest", ".gh", "zip"),
    (b"\xef\xbb\xbf<?xml?>", ".gh", "xml"),
    (b"  \r\n<Archive/>", ".gh", "xml"),
    (b"not xml at all", ".ghx", "xml"),         # the XML parser reports it
    (b"not xml at all", ".gh", "binary"),
    (b"<\x00\x01\x02 deflate data", ".ghx", "binary"),  # '<' can start a deflate stream
    (b"\xec\xbd\x09\x38", ".ghx", "binary"),
])
def test_detect_format(head, suffix, expected):
    assert detect_format(head, suffix) == expected


def test_binary_content_named_ghx_is_read_with_warning(fx, tmp_path):
    p = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "renamed.ghx")
    m = read_manifest(p)
    assert m.source_format == "gh"
    assert any("binary .gh archive, not XML" in w for w in m.warnings)
    assert _same_manifest(m, read_manifest(fx["two_plugins.ghx"]))


def test_xml_content_named_gh_is_read_as_ghx(fx, tmp_path):
    p = tmp_path / "really_xml.gh"
    p.write_bytes(fx["two_plugins.ghx"].read_bytes())
    m = read_manifest(p)
    assert m.source_format == "ghx"
    assert any("contains XML" in w for w in m.warnings)


def test_other_tools_still_reject_gh(fx, tmp_path):
    from ghxdeps.manifest import GhxError
    p = W.ghx_to_gh(fx["two_plugins.ghx"], tmp_path / "x.gh")
    with pytest.raises(GhxError, match="binary .gh file"):
        read_definition(p)
    root, definition = read_definition(p, allow_gh=True)
    assert root.get("name") == "Root" and definition.get("name") == "Definition"


def _archive(version=(0, 2, 2), extra=b""):
    tree = ET.fromstring(f"""<Archive name="Root"><items count="1">
      <item name="ArchiveVersion" type_name="gh_version" type_code="80">
      <Major>{version[0]}</Major><Minor>{version[1]}</Minor><Revision>{version[2]}</Revision></item></items>
      <chunks count="1"><chunk name="Definition"/></chunks></Archive>""")
    return W.encode_chunk(tree) + extra


def test_unseen_archive_version_warns():
    _, warnings = parse_gh_bytes(W.deflate(_archive((0, 3, 0))))
    assert any("0.3.0 was not seen in testing" in w for w in warnings)


def test_trailing_bytes_warn():
    _, warnings = parse_gh_bytes(W.deflate(_archive(extra=b"\x00" * 7)) + b"junk")
    assert "7 byte(s) after the end of the archive were ignored." in warnings
    assert "4 byte(s) after the end of the compressed stream were ignored." in warnings


def test_bad_utf8_and_control_characters_warn_and_are_replaced():
    body = (W.chunk_header("Root", 2, 0) + W.item_header("A", 10) + W.string(b"ok\xff")
            + W.item_header("B", 10) + W.string("x\x07y"))
    root, warnings = parse_gh_bytes(W.deflate(body))
    a, b = root.findall("items/item")
    assert a.text == "ok\ufffd" and b.text == "x?y"
    assert len(warnings) == 2


def test_reader_record_is_marked_best_effort():
    assert READER == {"name": "ghio-binary", "version": 1, "best_effort": True}
    assert Limits().max_inflated_bytes == 256 * 1024 * 1024


def test_large_archive_is_read_quickly():
    """About 50 MB inflated: 200,000 small chunks plus one 40 MB byte array."""
    import time
    one = (W.chunk_header("Object", 2, 0, 0) + W.item_header("Name", 10) + W.string("Box")
           + W.item_header("GUID", 9) + bytes(16))
    big = W.item_header("Blob", 20) + struct.pack("<i", 40_000_000) + bytes(40_000_000)
    body = W.chunk_header("Root", 1, 200_000) + big + one * 200_000
    assert len(body) > 49_000_000
    raw = W.deflate(body)
    t = time.perf_counter()
    root, _ = parse_gh_bytes(raw)
    elapsed = time.perf_counter() - t
    assert len(root.find("chunks")) == 200_000
    # Target is under 3 s on a CI runner; the assertion only guards against a hang or a
    # quadratic slow-down, so a busy runner does not fail the suite.
    assert elapsed < 10.0, elapsed
