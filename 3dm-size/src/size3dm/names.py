"""Names for the numeric ids found in a .3dm archive.

The numeric values below are facts about the file format, taken from the
publicly readable openNURBS headers (opennurbs_3dm.h, opennurbs_defines.h)
and from files written by rhino3dm. No openNURBS code is used.
"""
from __future__ import annotations

_TABLE = 0x10000000
_REC = 0x20000000
_CRC = 0x8000
_SHORT = 0x80000000

# Top-level chunks, in the order Rhino writes them.
SECTIONS = {
    0x00000001: "start section",
    0x00007FFF: "end of file",
    _TABLE | 0x10: "material",
    _TABLE | 0x11: "layer",
    _TABLE | 0x12: "light",
    _TABLE | 0x13: "object",
    _TABLE | 0x14: "properties",
    _TABLE | 0x15: "settings",
    _TABLE | 0x16: "bitmap",
    _TABLE | 0x17: "user",
    _TABLE | 0x18: "group",
    _TABLE | 0x19: "font",
    _TABLE | 0x20: "dimstyle",
    _TABLE | 0x21: "instance definition",
    _TABLE | 0x22: "hatch pattern",
    _TABLE | 0x23: "linetype",
    _TABLE | 0x24: "obsolete layer set",
    _TABLE | 0x25: "texture mapping",
    _TABLE | 0x26: "history",
}

# Records inside the tables (only the ones worth naming in a size report).
RECORDS = {
    _REC | _CRC | 0x21: "revision history",
    _REC | _CRC | 0x22: "notes",
    _REC | _CRC | 0x23: "preview image",
    _REC | _CRC | 0x24: "application",
    _REC | _CRC | 0x25: "compressed preview image",
    _REC | _SHORT | 0x26: "openNURBS version",
    _REC | _CRC | 0x27: "file name",
    _REC | _CRC | 0x135: "plug-in list",
    _REC | _CRC | 0x31: "units and tolerances",
    _REC | _CRC | 0x32: "render mesh settings",
    _REC | _CRC | 0x33: "analysis mesh settings",
    _REC | _CRC | 0x34: "annotation settings",
    _REC | _CRC | 0x35: "named construction planes",
    _REC | _CRC | 0x36: "named views",
    _REC | _CRC | 0x37: "views",
    _REC | _CRC | 0x3D: "render settings",
    _REC | _CRC | 0x3F: "grid defaults",
    _REC | _CRC | 0x134: "settings attributes",
    _REC | _CRC | 0x136: "render user data",
    _REC | _CRC | 0x90: "bitmap",
    _REC | _CRC | 0x40: "material",
    _REC | _CRC | 0x50: "layer",
    _REC | _CRC | 0x60: "light",
    _REC | _CRC | 0x70: "object",
    _REC | _CRC | 0x73: "group",
    _REC | _CRC | 0x74: "font",
    _REC | _CRC | 0x75: "dimstyle",
    _REC | _CRC | 0x76: "instance definition",
    _REC | _CRC | 0x77: "hatch pattern",
    _REC | _CRC | 0x78: "linetype",
    _REC | _CRC | 0x7A: "texture mapping",
    _REC | _CRC | 0x7B: "history record",
    _REC | _CRC | 0x80: "plug-in id",
    _REC | 0x81: "plug-in data",
}

# ON::object_type values written in the object record "type" chunk.
OBJECT_TYPES = {
    0x1: "point",
    0x2: "point cloud",
    0x4: "curve",
    0x8: "surface",
    0x10: "brep",
    0x20: "mesh",
    0x100: "light",
    0x200: "annotation",
    0x800: "instance definition",
    0x1000: "instance reference",
    0x2000: "text dot",
    0x8000: "detail view",
    0x10000: "hatch",
    0x20000: "morph control",
    0x40000: "subd",
    0x08000000: "cage",
    0x10000000: "phantom",
    0x20000000: "clipping plane",
    0x40000000: "extrusion",
}

# Plug-in / application ids. Only ids named in the openNURBS sources are listed:
# opennurbs_statics.cpp (ON_opennurbs4_id .. ON_opennurbs8_id) and a comment in
# opennurbs_material.cpp that gives the RDK plug-in id. Anything else is shown
# as a bare id.
KNOWN_IDS = {
    "17b3ecda-17ba-4e45-9e67-a2b8d9be520d": "openNURBS library (id used by archives from openNURBS 4)",
    "c8cda597-d957-4625-a4b3-a0b510fc30d4": "openNURBS library (id used from openNURBS 5)",
    "7b0b585d-7a31-45d0-925e-bdd7ddf3e4e3": "openNURBS library (id used from openNURBS 6)",
    "523bfe6e-ef49-4b75-a8d6-253faf5044d3": "openNURBS library (id used from openNURBS 7)",
    "50ede5c9-1487-4b4c-b3aa-6840b460e3cf": "openNURBS library (id used from openNURBS 8)",
    "16592d58-4a2f-401d-bf5e-3b87741c1b1b": "Render Development Kit (RDK) plug-in",
}

RHINO_FORMATS = {50: "Rhino 5", 60: "Rhino 6", 70: "Rhino 7", 80: "Rhino 8", 90: "Rhino 9"}
