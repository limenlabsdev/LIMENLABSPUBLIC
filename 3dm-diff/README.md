# 3dm-diff

> **v0.1.0, alpha.** Part of [LIMEN Labs Public](https://github.com/limenlabsdev/LIMENLABSPUBLIC). Tested on synthetic files only; please report what you find in an issue.

`3dm-diff` compares two Rhino `.3dm` files without Rhino and tells you what changed between them: objects added, removed, or changed (geometry, layer, name, user text), layers added, removed, renamed, or restyled, and document settings and document user text. It prints Markdown for people or JSON for scripts, uses `diff`-style exit codes, and can act as a **git textconv driver**, so `git diff` on a `.3dm` shows readable line changes instead of "Binary files differ".

It reads the files with McNeel's `rhino3dm` (openNURBS) and never modifies them.

## Install (from a checkout)

```text
python -m pip install ./3dm-diff        # Python 3.10–3.14; installs rhino3dm>=8,<9
python -m pip install -e "./3dm-diff[test]" && python -m pytest 3dm-diff/tests
```

## Use

```text
3dm-diff tower_P01.3dm tower_P02.3dm
3dm-diff old.3dm new.3dm --format json --output changes.json
3dm-diff old.3dm new.3dm --match-geometry       # pair objects whose ID changed but geometry did not
3dm-diff old.3dm new.3dm --ignore user_text     # skip a field (name, user_text, layer)
```

Example output (from the synthetic fixtures in `scripts/make_fixtures.py`):

```text
Objects: 1 added, 1 removed, 2 changed, 1 unchanged. 2 layer changes; document settings changed; document text changed.

| Change | Object ID | Type | Layer | Detail |
|---|---|---|---|---|
| added | 20000000-…-000000000005 | Brep | A-WALL | C1 |
| removed | 20000000-…-000000000004 | LineCurve | A-WALL | Grid A |
| changed | 20000000-…-000000000002 | Brep | A-WALL | geometry (bounding-box centre moved 500 millimeters, same size) |
| changed | 20000000-…-000000000003 | Brep | A-DOOR-INT | layer: A-DOOR → A-DOOR-INT; user text fire_rating: 30 → 60 |
```

| Exit code | Meaning |
|---|---|
| 0 | No differences |
| 1 | Differences found |
| 2 | A file could not be read, the command line was wrong, or the installed rhino3dm has an API shape this version does not handle (one line on stderr naming the rhino3dm version) |

### `git diff` for .3dm files

```text
echo "*.3dm diff=3dm" >> .gitattributes
git config diff.3dm.textconv "3dm-diff --textconv"
git diff model.3dm
```

`--textconv` prints one line per setting, layer, and object, sorted by layer, type, and ID, so a revision shows up as `-`/`+` lines. Each object line has a 12-character geometry hash.

### Unreleased changes on main

These are on `main` and not in the released v0.1.0.

**Archive provenance.** The Markdown report names each file's Rhino version after the tool line, and adds a `Note:` line when a file is newer than the installed `rhino3dm` (notes never change the exit code):

```text
3dm-diff 0.1.0, rhino3dm 8.35.0.
Old: tests/data/inventory_v8.3dm (Rhino 8 file, archive version 80)
New: tests/data/line_v9.3dm (Rhino 9 file, archive version 90)

Note: New file is a Rhino 9 file read with rhino3dm 8.35.0. Objects or data types added in Rhino 9 may be skipped or misread, so differences in them may not be shown.
```

**Block definitions.** Geometry stored inside block definitions is still compared, but it is no longer counted as model objects. The `Objects:` summary counts model objects only (a placed block is one object), a second summary line counts the definition geometry, and its rows are marked `(block definition)`:

```text
Objects: 0 added, 0 removed, 0 changed, 1 unchanged.
Block definitions: 0 added, 0 removed, 1 changed, 0 unchanged.
```

```text
| changed (block definition) | a5922a47-28b5-7247-b467-450f628e2e02 | LineCurve | InsideBlockOnly | geometry (bounding-box centre moved 500 millimeters, size changed) |
```

In `--textconv` output, definition geometry lines end in ` block_definition`, so the first `git diff` after upgrading shows those lines as changed once:

```text
object InsideBlockOnly LineCurve a5922a47-28b5-7247-b467-450f628e2e02 geom=86c0cff6e4f4 block_definition
```

**JSON** (`schema_version` `"1.1"`; additive only, v0.1.0 JSON has no `schema_version` and counts as 1.0):

- `schema_version`.
- `old_file` and `new_file`: `archive_version`, `rhino_version`, `created_by`, `last_edited_by` (empty strings when the file does not record them).
- `notes`: a list of the `Note:` strings; empty when there are none.
- In `summary`: `block_definition_objects_added`, `block_definition_objects_removed`, `block_definition_objects_changed`, `block_definition_objects_reidentified`, `block_definition_objects_unchanged`. The `objects_*` keys count model objects only.
- Each object entry under `objects` (`added`, `removed`, `changed`, `reidentified`) has `"block_definition": true` or `false`.

**rhino3dm 9.** The pin is still `rhino3dm>=8,<9`, and the released v0.1.0 does not support rhino3dm 9. On main, the test suite passes with `rhino3dm` 9.2.0b2 (a pre-release) on Linux, as well as with 8.35.0. That is automated testing of the Python library only: no file saved by Rhino 9 itself has been checked, and results have not been compared with the Rhino application. A one-line model written by rhino3dm 8 and by rhino3dm 9 diffs as identical (`tests/data/line_v9.3dm`).

## Single-model reports

| Command | JSON output |
|---|---|
| `3dm-views model.3dm` | Saved named views in archive order, with projection type, camera location in model coordinates, and direction and up vectors as stored. Excludes ordinary working viewports. Returns an empty array for a model without named views. |
| `3dm-layers model.3dm` | One row per layer with its ID, full path, visibility, lock state and direct object count. Includes empty layers. Unresolved layer indices have their own row with null ID and path. Counts are from the saved object table, without expanding block placements. On main (unreleased), `objects` counts model objects only and a new key `block_definition_objects` counts geometry stored inside block definitions, so a layer used only inside a block shows `"objects": 0, "block_definition_objects": 1`. |
| `3dm-tags model.3dm` | Document user text plus object IDs, names and attribute user strings for tagged objects. Geometry-attached user data is outside its scope. Rows for geometry stored inside a block definition carry `"block_definition": true`. |
| `3dm-duplicates model.3dm` | Groups of object IDs with the same SHA-256 digest of serialized geometry, regardless of layer or attribute name. Distinct serializations of visually identical shapes may differ. Objects the library cannot hash appear in a separate list. Geometry stored inside block definitions is never grouped (it cannot be selected in the model); `block_definition_objects_skipped` counts it. |


`python -m pip install ./3dm-diff` installs them with `3dm-diff`. They were added after the 0.1.0 release and are not in a tagged release yet, so install from a checkout of `main`. They have no `--version` option; `3dm-diff --version` gives the package and `rhino3dm` versions. Redirect stdout to save a report. Successful reads exit 0, including empty results. Invalid input exits 2 with a diagnostic on stderr. These tools read the file without modifying it. On main (unreleased), if the installed `rhino3dm` has an API shape a command does not handle, it prints one line to stderr naming the command and the `rhino3dm` version (`3dm-layers: could not read model data with rhino3dm <version> (<error>). Please report this.`) and exits 2 instead of printing a traceback.

Example: `3dm-layers rev1.3dm` on the synthetic fixture from `scripts/make_fixtures.py` (first two of three rows; `index` is the layer table index):

```json
[
  {
    "id": "10000000-0000-4000-8000-000000000001",
    "index": 0,
    "path": "A-WALL",
    "objects": 3,
    "visible": true,
    "locked": false
  },
  {
    "id": "10000000-0000-4000-8000-000000000002",
    "index": 1,
    "path": "A-DOOR",
    "objects": 1,
    "visible": true,
    "locked": false
  }
]
```

## How it decides what changed

- **Matching:** objects and layers are matched by their IDs (GUIDs), which Rhino keeps when a file is saved. Copy/Paste, Import, or some scripts give objects new IDs. With `--match-geometry`, a removed object and an added object that have identical geometry, type, and layer are shown as one *re-identified* object.
- **Geometry:** two objects have the same geometry when the SHA-256 of their openNURBS serialization (from `rhino3dm`'s `Encode()`) is the same. That is exact, not a tolerance check. For changed geometry the report also gives how far the bounding-box centre moved and whether the box changed size. It does not measure how much the shape changed.
- **Attributes:** layer (full path), object name, and user text (key/value). Colors, materials, display order, and groups are not compared in v0.1.

## Limits (read before relying on it)

- Tested on synthetic files generated with `rhino3dm` 8.35.0 on Linux only. Not tested on files saved by different Rhino versions. Equal geometry may serialize differently across versions; that would appear as a geometry change with the same bounding box.
- Block definitions as records (name, description) are not compared; on main, the geometry stored inside them is compared and marked as block-definition geometry. Annotations' text content, materials, views, and plug-in data are not compared.
- Object geometry that `rhino3dm` cannot read is shown as type `Unknown` with no hash.
- No GUI, no network, no telemetry.

### Known issues (unreleased, on main)

- `3dm-duplicates` and `3dm-tags` do not yet separate block-definition geometry: identical geometry inside a definition and in the model is grouped together as duplicates, and user text on definition geometry is listed like a model object.
- A file whose header has been damaged to an archive version that no Rhino writes (for example 99) can be read as an almost empty model, with a placeholder layer whose ID changes on every read.

## Report issues

Open an issue at https://github.com/limenlabsdev/LIMENLABSPUBLIC/issues with the command you ran, the output of `3dm-diff --version`, your operating system and Python version, and the output. Attach a file only if you are allowed to share it.

## License

MIT (see LICENSE). `rhino3dm` is McNeel's, under the MIT license. No third-party code is included.
