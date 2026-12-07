# Changelog

## 0.1.0 (2026-12-06)

First version.

- `3dm-size FILE [--top N] [--format text|markdown|json]`: a byte breakdown of a Rhino `.3dm` file read from its chunk structure, without Rhino or `rhino3dm`.
- Every byte of the file in one named section (header, start section, each table, end marker, bytes after it); record counts and a breakdown of the records inside each table.
- Objects by type, the N largest objects with id and layer index, and a split of the object bytes into geometry, user data on the geometry, attributes, user data on the attributes, history and other.
- The user table grouped by plug-in id and the user data attached to objects grouped by application id. Only ids that the openNURBS source names get a name (the RDK plug-in and the openNURBS library ids).
- JSON output `3dm-size/1`. Exit codes 0 (scanned), 1 (scanned with structure problems), 2 (not scanned).
- Reads archive versions 50 and later (Rhino 5 and newer). Older archives are refused.
- Truncated or damaged files give listed problems, not a traceback; group counts are capped.
- Tested on synthetic files only, with Python 3.10 to 3.14 on Linux: files written by rhino3dm 8.35.0 (archive versions 50, 60, 70, 80) and 9.2.0b2 (archive version 90), and hand-built files. Not tested on files written by Rhino, on Windows or on macOS. CRCs are not checked.
