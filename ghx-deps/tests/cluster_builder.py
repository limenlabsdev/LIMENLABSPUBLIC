"""Test-only builders for definitions that contain clusters (own code, synthetic data).

A cluster's inner archive is a ``Document`` chunk (objects, optional libraries) that is
raw-deflated and stored as the ``ClusterDocument`` byte array of a ``Cluster`` object. The
same element tree gives the ``.ghx`` form (base64 text in ``<stream>``) and, through
``ghbin_writer``, the binary ``.gh`` form.
"""

from __future__ import annotations

import base64
import xml.etree.ElementTree as ET

import ghbin_writer as W

GUID_CLUSTER = "f31d8d7a-7536-4cf2-9679-6a5f8a1b3b4d"
GUID_SLIDER = "57da07bd-ecab-415d-9d86-af36d7073abc"
GUID_PLUGIN = "11111111-2222-3333-4444-555555555555"


def chunk(name, items=(), chunks=(), index=None):
    el = ET.Element("chunk", name=name)
    if index is not None:
        el.set("index", str(index))
    if items:
        box = ET.SubElement(el, "items", count=str(len(items)))
        for n, type_name, text in items:
            ET.SubElement(box, "item", name=n, type_name=type_name).text = text
    if chunks:
        box = ET.SubElement(el, "chunks", count=str(len(chunks)))
        for c in chunks:
            box.append(c)
    return el


def library(name, lib_id, version="1.0.0.0"):
    return chunk("Library", [("Name", "gh_string", name), ("Id", "gh_guid", lib_id),
                             ("Version", "gh_string", version), ("AssemblyVersion", "gh_string", version),
                             ("AssemblyFullName", "gh_string", f"{name}, Version={version}"),
                             ("Author", "gh_string", "Test Author")], index=0)


def obj(name, guid, *extra_items, cluster=None, index=0):
    """An Object chunk; ``cluster`` is an inner Document element stored as ClusterDocument."""
    container = chunk("Container", [("Name", "gh_string", name), *extra_items])
    if cluster is not None:
        stream = ET.Element("item", name="ClusterDocument", type_name="gh_bytearray", type_code="20")
        data = W.deflate(W.encode_chunk(cluster))
        ET.SubElement(stream, "stream", length=str(len(data))).text = base64.b64encode(data).decode()
        container.find("items").append(stream)
        container.find("items").set("count", str(len(container.find("items"))))
    return chunk("Object", [("GUID", "gh_guid", guid), ("Name", "gh_string", name)], [container], index=index)


def document(objects=(), libs=(), tag="Document", items=()):
    chunks = [chunk("DefinitionObjects", [("ObjectCount", "gh_int32", str(len(objects)))], list(objects))]
    if libs:
        chunks.append(chunk("GHALibraries", [("Count", "gh_int32", str(len(libs)))], list(libs)))
    return chunk(tag, [("plugin_version", "gh_string", "1.0.0")] + list(items), chunks)


def cluster_object(inner, name="Cluster", index=0):
    return obj(name, GUID_CLUSTER, cluster=inner, index=index)


def definition(objects=(), libs=()):
    """A Root archive with a Definition chunk (the shape ghx-deps reads)."""
    ver = ET.Element("item", name="ArchiveVersion", type_name="gh_version")
    for k, v in (("Major", "0"), ("Minor", "2"), ("Revision", "2")):
        ET.SubElement(ver, k).text = v
    root = ET.Element("Archive", name="Root")
    items = ET.SubElement(root, "items", count="1")
    items.append(ver)
    inner = document(objects, libs, tag="Definition")
    chunks = ET.SubElement(root, "chunks", count="1")
    chunks.append(inner)
    return root


def nested(depth, leaf_lib=None):
    """A Document with a cluster inside a cluster ... ``depth`` clusters deep."""
    inner = document([obj("Leaf", GUID_SLIDER)], [leaf_lib] if leaf_lib is not None else ())
    for _ in range(depth - 1):
        inner = document([cluster_object(inner)])
    return inner


def write(root, path, form):
    """Write ``root`` as ``.gh`` (binary) or ``.ghx`` (XML) at ``path``; returns the path."""
    if form == "gh":
        path.write_bytes(W.tree_to_gh(root))
    else:
        ET.indent(root)
        path.write_bytes(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    return path


def raw_cluster_object(payload: bytes, name="Cluster", index=0):
    """A Cluster object whose ClusterDocument bytes are exactly ``payload`` (for damaged-data tests)."""
    o = obj(name, GUID_CLUSTER, index=index)
    stream = ET.Element("item", name="ClusterDocument", type_name="gh_bytearray", type_code="20")
    ET.SubElement(stream, "stream", length=str(len(payload))).text = base64.b64encode(payload).decode()
    items = o.find("chunks/chunk/items")
    items.append(stream)
    items.set("count", str(len(items)))
    return o
