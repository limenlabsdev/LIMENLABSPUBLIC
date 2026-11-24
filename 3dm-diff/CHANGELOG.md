# Changelog

## Unreleased (on main; not released)

- New commands: `3dm-layers` (objects per layer, including empty layers), `3dm-tags` (document and object user text), `3dm-duplicates` (objects with identical serialized geometry) and `3dm-views` (saved named views and their camera frames). Each reads one file and prints JSON.
- rhino3dm 9.x readiness through the same `_rh.py` module as inspect3dm (layer visibility/lock, object IDs, bounding boxes, document text, missing-file reads). Pin stays `rhino3dm>=8,<9`.
- Fixed: document user text was silently read as empty under rhino3dm 9.2 (the string table has no `len`/indexing there). Errors reading document text are no longer swallowed.
- Archive provenance: the Markdown header shows each file's Rhino version (`Old: a.3dm (Rhino 8 file, archive version 80)`), and a `Note:` line appears when a file is newer than the installed rhino3dm. JSON gains `old_file` / `new_file` blocks, `notes`, and `schema_version` `"1.1"` (additive only). Notes never change the exit code. `--textconv` output is unchanged.
- A same-content Rhino 8 and Rhino 9 archive of one line diff as identical (geometry hashes match across archive versions on this sample; `tests/data/line_v9.3dm`, written by rhino3dm 9.2.0b1).
- `3dm-layers`, `3dm-tags` and `3dm-duplicates` read layer flags, object IDs and document text through `_rh.py`, so they run under rhino3dm 9.x. Their JSON output is unchanged (golden files in `tests/data/`, checked for a file written by rhino3dm 8 and one written by rhino3dm 9). If the installed rhino3dm has an API shape these commands do not handle, they print one line to stderr naming the command and the rhino3dm version and exit 2, instead of a traceback.
- A guard test fails if code outside `_rh.py` uses one of the rhino3dm calls that changed shape in 9.x.
- Fixed: read-error messages now form a sentence (`Could not read 'x.3dm': the file is empty (0 bytes). ...`), matching inspect3dm.
- Fixed: a file you lack permission to read is reported as `permission denied` instead of "not a readable .3dm file (or is truncated)".
- Fixed: `No differences. 1 object unchanged.` (was "1 objects").
- `DIFF3DM_FIXTURES=<folder>` runs the suite on prebuilt fixtures.
- The test suite passes with rhino3dm 8.35.0 and with the 9.2.0b2 pre-release on Linux. This is automated testing of the Python library only; Rhino 9 itself has not been checked.
- Geometry stored inside block definitions is no longer counted as model objects. rhino3dm lists it in the object table, so it was added to the object counts. It is still compared, but the `objects_*` summary counts now cover model objects only, and new summary keys `block_definition_objects_added`, `_removed`, `_changed`, `_reidentified` and `_unchanged` count the definition geometry. Object rows in JSON carry `"block_definition": true/false`, the Markdown report adds a "Block definitions:" line and marks rows "(block definition)", and `--textconv` lines end in ` block_definition`. All JSON changes are additive.
- `3dm-layers`: `objects` counts model objects only. Geometry stored inside block definitions is counted in a new per-row key `block_definition_objects`, so a layer used only inside a block now shows `"objects": 0, "block_definition_objects": 1` instead of `"objects": 1`.
- Placed blocks are reported as `InstanceReference` on every rhino3dm version (`_rh.geometry_type_name`). rhino3dm 9.x names the class `InstanceReferenceGeometry`, so the same file showed a different object type depending on the installed rhino3dm.
- Fixed: `3dm-duplicates` grouped geometry stored inside block definitions with model objects, so blocks that share a shape were reported as one "duplicate" group of objects nobody can select in the model. Definition geometry is now skipped and counted in a new top-level key `block_definition_objects_skipped`; `groups` and `unhashed_object_ids` cover model objects only (additive JSON change).
- `3dm-tags`: rows for tagged geometry stored inside a block definition now carry `"block_definition": true`, so they can be told apart from model objects. Model-object rows are unchanged (additive JSON change).
- Fixed: if the installed rhino3dm has an API shape `3dm-diff` does not handle, it now prints one line to stderr naming the rhino3dm version and exits 2, like `3dm-layers`. It used to print a traceback and exit 1, which means "differences found".
- Known issues: see "Known issues (unreleased, on main)" in the [README](README.md#known-issues-unreleased-on-main).

## 0.1.0 (2026-11-15)

- First public release: an ID-based diff of two `.3dm` files covering objects, layers, document settings, and document user text. It produces Markdown and JSON, uses `diff`-style exit codes, and has `--match-geometry`, `--ignore`, and a `--textconv` mode for `git diff`.
- Tested on synthetic files written with rhino3dm 8.35.0 on Linux only. Not tested across Rhino versions.
