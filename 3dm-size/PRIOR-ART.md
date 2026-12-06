# What exists already, and why this is different (checked 2026-12-06)

| Existing | What it does | Gap left |
|---|---|---|
| Rhino **`Audit3dmFile`** (a Rhino command; McNeel wiki "How did my file size get so huge?", https://wiki.mcneel.com/rhino/checkreducefilesize) | Prints the bitmap, material, object (per object from Rhino 6) and user-data tables of a file, open or on disk | Needs Rhino and a licence; long text read by eye; the file has to open |
| Rhino **`SaveSmall`**, **`Purge`**, **`-SaveAs`** with `SavePlugInData=No`, **`TestPurgeBitmapTable`** (McNeel Discourse threads on file size, e.g. https://discourse.mcneel.com/t/removing-embedded-bitmaps/103990) | Remedies tried one by one | Need Rhino; they change the file; no breakdown |
| **rhino3dm** (https://github.com/mcneel/rhino3dm, MIT) | Reads a model in Python, JavaScript or .NET | No byte sizes per table, object or plug-in were found in its API; needs a compiled wheel |
| **cadmpeg** (https://github.com/cadmpeg/cadmpeg, Apache-2.0, Rust) | A CAD interchange project with a Rhino 3DM codec; `inspect` returns chunk and table structure | Not installed or run here, so whether it reports bytes per table or plug-in is unverified; needs a Rust toolchain |
| **rhino3dm-rs** (https://github.com/lucas-vitrus/rhino3dm-rs, MIT, Rust) | `rhino3dm-index` prints table counts and object-record framing (from its README) | Counts, not a byte breakdown; Rust |
| **openNURBS** (https://github.com/mcneel/opennurbs, C++) | The reference implementation of the format | A C++ build; not used as code here |

**What 3dm-size adds:** a small command, with no dependencies, that works on a file without opening it in Rhino and prints a byte breakdown by table, object type, largest objects and plug-in record, as text, Markdown or JSON.

Where the format facts came from: the chunk framing, table type codes, the object-record layout and the object-type numbers are taken from the comments and enums in McNeel's public openNURBS headers (`opennurbs_3dm.h`, `opennurbs_defines.h`) and the format note in the cadmpeg repository, and were checked by walking files written by rhino3dm. The ids that get a name come from `opennurbs_statics.cpp` and a comment in `opennurbs_material.cpp`. The offsets of the object id and layer index in an attributes chunk and of the application id in a user-data header were measured on files and checked against rhino3dm's own object ids. **No openNURBS, cadmpeg or rhino3dm-rs code is used or copied.** The openNURBS licence is not the MIT licence; only numeric facts about the format are used here. The fixtures are made up and written by rhino3dm.

Sources were read only; nobody was contacted.
