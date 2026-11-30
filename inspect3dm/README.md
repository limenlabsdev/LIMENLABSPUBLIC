# 3dm-inspect

`3dm-inspect` checks Rhino `.3dm` files against a rule profile without Rhino, so you can inspect one model or a whole folder in batch, on a file server, or in CI (including Linux). It reports invalid objects, model units and tolerances, open or non-manifold meshes, layer hygiene, and (with `--profile revit`) edges and curves shorter than Revit's short-curve tolerance and geometry beyond Revit's distance limits, as a Markdown report for people or JSON for machines, with exit codes for CI. Input: a `.3dm` file or a folder. Output: a report on standard output or in a file.

Validity results come from McNeel's openNURBS library (via rhino3dm). They may differ from Rhino's Check command. This tool reports problems; it does not repair models, and it is not a substitute for Check, SelBadObjects, or your own review.

## What it does not do

- It does not repair, modify, or write back to your `.3dm` files. It only reads them.
- It does not claim parity with Rhino's `Check`. Parity has not been tested on a Rhino host.
- It does not run Rhino-only analysis (self-intersections, `MeshRepair`-level diagnostics).
- It does not run Revit. The `revit` profile checks a file against published or widely reported Revit limits; a clean report does not guarantee that Revit will import the file.
- It does not approve or certify a model. A clean report means no findings for the chosen profile, nothing more.
- No GUI, no telemetry, no network calls.

This is v0.2, an alpha release, not a finished product. v0.2 has been run and tested on Linux only. The `revit` profile has been tested on synthetic files only; it has not been checked against imports in Revit. Windows and macOS should install via `rhino3dm` wheels but are untested. Large (5–10 GB) files are untested.

## Install

Requires Python 3.10–3.14 on Windows, macOS, or Linux (the versions and platforms that `rhino3dm` 8.x publishes wheels for). The Python package is `inspect3dm`; it installs the `3dm-inspect` command.

There is no PyPI or Food4Rhino listing. Install from a checkout of this repository:

```text
git clone https://github.com/limenlabsdev/LIMENLABSPUBLIC.git
cd LIMENLABSPUBLIC
python -m pip install ./inspect3dm
```

For development, including tests:

```text
python -m pip install -e "./inspect3dm[test]"
```

This installs `rhino3dm>=8,<9` as a dependency.

## First run

From the `inspect3dm` directory in the checkout, inspect the provided sample file:

```text
cd inspect3dm
3dm-inspect samples/sample.3dm
```

It prints this report and exits with code 1, because the sample contains one invalid object:

```text
Result: fail. 1 file inspected (0 pass, 1 fail); 1 error, 1 warning.

3dm-inspect 0.3.0, rhino3dm 8.35.0. Profile: default. Fail on: error.

## samples/sample.3dm

Status: fail. 1 error, 1 warning. 2 objects, 2 layers.

Units: millimeters. Absolute tolerance: 0.001 millimeters. Angle tolerance: 1 degree.

File format: Rhino 8 (archive version 80).

| Severity | Rule | Object ID | Type | Layer | Message |
|---|---|---|---|---|---|
| Error | validity | 97792e56-e576-db4f-af5d-79619c8905ad | LineCurve | A-WALL | Line points are coincident. |
| Warning | empty_layer | — | Layer | A-ANNO | Layer has no objects (on it or its sublayers). |

Next steps in Rhino: Check, SelBadObjects.

---

Validity is checked with openNURBS (via rhino3dm) and may differ from Rhino's Check command. This report does not repair models and is not a substitute for Check or for your own review.
```

The report starts with one summary line, then the tool line, then each file's settings and a findings table (errors first). The "File format" line says which Rhino version wrote the file; it is read from the file header, so it also appears for a file that could not be read in full. If the model has block definitions, a line after the status line counts the geometry stored inside them separately, for example:

```text
Status: pass. 0 errors, 0 warnings. 2 objects, 1 layer.

Block definitions contain 3 objects (not counted above; rules still check them).
```

The object count covers model objects only: a placed block is one object, however much geometry its definition holds. Rules still check the geometry inside definitions. When there are validity or mesh findings, one line points to the matching Rhino commands. Those are pointers; `3dm-inspect` does not run them:

- Validity findings: `Check`, `SelBadObjects`.
- Mesh findings: `CheckMesh`, `MeshRepair`.
- Short-edge findings (`revit` profile): `ShowEdges`, `MergeAllEdges`, `RebuildEdges`.
- Extents findings (`revit` profile): `Zoom` (Extents), `Move`.

For a folder, a one-line-per-file index comes before the per-file sections:

```text
3dm-inspect exports/
```

Folders are searched recursively for `*.3dm` (case-insensitive), in sorted order. An unreadable file is recorded as `unreadable` and the run continues.

## Use in CI

Use `--format json` in CI and choose what fails the build with `--fail-on`:

```text
3dm-inspect exports/ --format json --output report.json
3dm-inspect exports/ --format json --fail-on warning
```

- `--fail-on error` (default): errors fail the run; warnings are informational.
- `--fail-on warning`: any finding fails the run.
- `--fail-on never`: report only. Unreadable files still exit 2.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | All files were read and no finding met `--fail-on`. The run result (Markdown first line and JSON `summary.result`) is `pass`, or `report` (`Result: report only.`) when `--fail-on never` and findings are present. |
| 1 | All files were read and one or more findings met `--fail-on`. The run result is `fail`. |
| 2 | Usage error, invalid profile, no `.3dm` files found in a folder, or a file could not be read. A folder run continues past an unreadable file and exits 2. When a report is produced, the run result is `incomplete` (`Result: incomplete.`). Usage errors and empty folders print an error message and exit 2 with no report. |

An empty folder exits 2, so CI cannot pass when nothing was inspected:

```text
No .3dm files found in 'exports/'. Check the path, or pass a .3dm file directly.
```

### Informational findings (new in 0.2.1)

Some findings have severity `info` and appear in the table as `Info` rows. They never count as errors or warnings, never change the run result, and never change the exit code (with any `--fail-on`):

- `archive_newer_than_reader`: the file was written by a newer Rhino than the installed `rhino3dm` (for example a Rhino 9 file read with rhino3dm 8.35.0): "This is a Rhino 9 file (archive version 90), read with rhino3dm 8.35.0. Objects or data types added in Rhino 9 may be skipped or misread, so they may not have been checked."
- `tool_error`: a check could not be evaluated on an object with the installed `rhino3dm` (for example "Could not evaluate validity for this object (AttributeError); it was not checked. Please report this case with your rhino3dm version."). That object was not checked by that rule. Because `info` findings do not fail a run, a CI run can pass with `tool_error` findings; check for them if you gate on the result.
- `mesh_checks_skipped` (mesh rules on): a mesh has more faces than `[rules.mesh] max_faces` (default 1,000,000), so the degenerate-face, duplicate-face and short-edge checks were not run on it. The closed and non-manifold checks still run. JSON `count` is the mesh's face count.
- `mesh_short_edges_skipped` (mesh rules on): `mesh_short_edges` could not run for the whole file, because the model absolute tolerance is 0 or unset, or because `short_edge_length_mm` is set and the model has no units, unset units, or custom units. Reported once per file, not per mesh, with `object_id`, `object_type` and `layer` `null`.

With `--fail-on error` or `warning`, these skips do not fail a run. If your gate relies on the mesh checks, also fail on `mesh_checks_skipped`, `mesh_short_edges_skipped` and `tool_error` in the JSON.

### JSON fields

Every run has `tool` (`3dm-inspect`), `tool_version`, `rhino3dm_version`, `profile`, `fail_on`, `generated_at`, `validation_basis` (`openNURBS via rhino3dm; may differ from Rhino Check`), `summary` (`result` is one of `pass`, `fail`, `report`, `incomplete`; also `exit_code`, file counts, `errors`, `warnings`), and `files`. Each file has `path`, `status` (`pass`, `fail`, or `unreadable`), units and tolerances (raw values plus `*_display` strings in model units and degrees), `summary`, `findings`, and `next_steps` when there is a Rhino command to point to. An unreadable file has a `message` instead of settings. Each finding has `severity` (`error`, `warning`, or `info`), `rule`, `object_id`, `object_type`, `layer`, and `message`. Findings from the v0.2 `short_edges` and `extents` rules also have `measured` and `threshold` (in model units), `units`, and `certainty` (`certain`, `uncertain`, or `near_threshold`); other findings are unchanged from v0.1.

Changes in 0.2.1 (JSON `schema_version` `"1.2"`; additive only, no field was removed or renamed; v0.2.0 reports have no `schema_version` field and count as 1.0):

- Top-level `schema_version`.
- Per file, a `file` block: `archive_version` (the 3dm archive version, e.g. `80`), `rhino_version` (e.g. `8`), `created_by` and `last_edited_by` (empty strings when the file does not record them). Present for unreadable files too when the header could be read.
- Per file, `block_definition_objects`: geometry stored inside block definitions, not included in `object_count`.
- `info` findings (`archive_newer_than_reader`, `tool_error`, `mesh_short_edges_skipped`) have `object_id`, `object_type` and `layer` set to `null` when they are not about one object.
- Schema 1.2: findings from the mesh face checks may carry `count` (how many faces or edges in that mesh have the problem) and `faces` (up to 10 face indices, in face order). `mesh_degenerate_faces` and `mesh_duplicate_faces` have `certainty` (`certain`), `count` and `faces`; `mesh_short_edges` has `measured` (the shortest edge), `threshold`, `units`, `certainty` and `count`, but no `faces`; `mesh_checks_skipped` has `count` (the face count). `mesh_not_closed` and `mesh_non_manifold` are unchanged. Keys that do not apply are left out rather than set to `null`.
- Five new rule ids can appear in `rule`: `mesh_degenerate_faces`, `mesh_duplicate_faces`, `mesh_short_edges` and the `info` rules `mesh_checks_skipped` and `mesh_short_edges_skipped`. They are only produced when `[rules.mesh]` is enabled (the `strict` profile, or a profile that turns it on).

If you read these reports in a script: read `schema_version` as "1.0 when missing", accept any 1.x, and ignore keys you do not know. A consumer written for 1.0 or 1.1 that does this keeps working; one that checks `schema_version == "1.1"` exactly, or that rejects unknown rule ids or keys, has to be updated. `summary.errors`, `summary.warnings`, `summary.result` and the exit code still count only `error` and `warning` findings.

Repeated runs on the same files and profile give identical JSON except `generated_at`.

## Options

| Option | Default | Purpose |
|---|---|---|
| `--profile NAME\|FILE` | `default` | Built-in profile (`default`, `strict`, `revit`) or a `.toml` profile file. |
| `--list-profiles` | | List the built-in profiles and exit. |
| `--format md\|json` | `md` | Report format. If omitted, inferred from an `--output` file ending in `.md` or `.json`. If both are given and disagree, exit 2. Never switched automatically by terminal type. |
| `--fail-on error\|warning\|never` | `error` | Which findings make the run exit 1. |
| `--output FILE` | standard output | Write the report to a file. |
| `--quiet` | off | One line per file plus a total (one line for a single file). No finding detail, no footer. With `--format json`, findings are omitted. |
| `--no-color` | color only on a terminal | Plain text. Color is also off when `NO_COLOR` is set or output is not a terminal. Severity is always written as a word. |
| `--help` | | Options, examples, exit codes. |
| `--version` | | Tool and `rhino3dm` versions. |

## Rules

| Profile section | Rule IDs in reports | Default severity | Default profile | Strict profile | Revit profile |
|---|---|---|---|---|---|
| `validity` | `validity` | error | on | on | on |
| `document` | `units`, `tolerance_range`, `angle_tolerance_range` | warning | on | on | on (units: error; tolerance: warning) |
| `mesh` | `mesh_not_closed`, `mesh_non_manifold`, `mesh_degenerate_faces`, `mesh_duplicate_faces`, `mesh_short_edges` (info `mesh_checks_skipped` above `max_faces`) | warning (error in strict); `mesh_short_edges` warning in every profile | off | on | off |
| `layers` | `layer_name`, `empty_layer`, `object_without_layer`, `object_on_default_layer` | warning | on (default-layer check off) | on (default-layer check on) | on (default-layer check off) |
| `short_edges` (v0.2) | `short_edges`, `short_edges_unmeasured` | error | off | off | on |
| `extents` (v0.2) | `extents` | warning | off | off | on |

When `short_edges` or `extents` is on and the model has no units (or custom units), those rules cannot convert their millimeter limits and report one `mm_rules_skipped` warning instead of staying silent.

- **validity**: openNURBS `IsValidWithLog` on every object; the openNURBS message is reported unedited, with object ID, type, and layer full path.
- **document**: warns when units are none or unset, or not in `allowed_units`; when absolute tolerance is outside `absolute_tolerance_min`–`absolute_tolerance_max` (default 0.0001–0.01, in model units, following McNeel forum guidance); and when angle tolerance (in degrees) is outside an optional range.
- **mesh**: `Mesh` objects only. Closed, manifold, degenerate faces, duplicate faces and short edges; see [Mesh checks](#mesh-checks-new-in-021) for what each finding means, its thresholds, and how to fix it. (v0.2.0 had only `mesh_not_closed`, using openNURBS `IsClosed`, and `mesh_non_manifold`.)
- **short_edges** (v0.2): every Brep edge (Extrusions are converted to their Brep form) and, with `include_curves = true`, every loose curve (each segment of polylines and polycurves) shorter than `min_length_mm`, converted to model units. rhino3dm has no curve-length function, so the tool brackets each length: a lower bound from sampled chords and an upper bound from the NURBS control polygon. If the upper bound is below the minimum the finding is `certain`; if the bounds straddle it, `uncertain`. Lengths up to `near_band` (default 10%) above the minimum get a `near_threshold` warning. An edge that cannot be read is reported as `short_edges_unmeasured`, not skipped silently.
- **extents** (v0.2): each object's bounding box (rhino3dm's `GetBoundingBox()`, which can be slightly larger than the geometry) is checked for its farthest corner from the world origin against `max_distance_from_origin_mm`, and the whole model's bounding-box diagonal against `max_total_extent_mm`. Distances are from the Rhino world origin; where the geometry lands in Revit also depends on how the file is positioned on import.
- **document `*_mm` keys** (v0.2): `absolute_tolerance_min_mm` / `absolute_tolerance_max_mm` are converted to model units; when set and the units are known, each replaces the model-unit key on the same side. `tolerance_severity` sets a separate severity for tolerance findings.
- **layers**: each layer name (not the full path) must match `name_pattern` (empty by default: no naming convention); a layer is empty when neither it nor its sublayers hold objects; objects whose layer index does not resolve to a layer; optionally objects on a layer named in `default_layer_names`.

### Mesh checks (new in 0.2.1)

These run only when `[rules.mesh]` is enabled: on in the `strict` profile, off in `default` and `revit`. They look at `Mesh` objects only (not Breps, Extrusions or SubD). Vertex positions are read in double precision and compared exactly: two vertices are "the same point" only when their stored coordinates are identical, with no welding tolerance. The face-level checks are named after categories in Rhino's mesh Check, but the definitions and thresholds below are ours and have **not** been compared with Rhino's `Check` or `CheckMesh` on a Rhino host.

| Rule | Severity | Reported when | One finding per |
|---|---|---|---|
| `mesh_not_closed` | `severity` (warning; error in strict) | some edge is not used by exactly two faces (an edge with one face is naked), the mesh has no edges, or a connected piece of the mesh encloses no volume (faces lying on top of each other, as in a doubled open surface) | mesh |
| `mesh_non_manifold` | `severity` | some edge is used by three or more faces | mesh |
| `mesh_degenerate_faces` | `severity` | a face has a repeated corner (same vertex index twice, or two corners at the same position), or zero area within floating-point resolution | mesh, with `count` and up to 10 `faces` |
| `mesh_duplicate_faces` | `severity` | a face has the same corner positions as an earlier face | mesh, with `count` and up to 10 `faces` |
| `mesh_short_edges` | `short_edge_severity` (warning in every profile) | an edge is shorter than the limit (model absolute tolerance × `short_edge_factor`, or `short_edge_length_mm`) | mesh, with `count`, `measured`, `threshold` |
| `mesh_checks_skipped` | info | the mesh has more than `max_faces` faces; degenerate, duplicate and short-edge checks were not run on it | mesh |
| `mesh_short_edges_skipped` | info | no usable limit for `mesh_short_edges` in this file (see [Informational findings](#informational-findings-new-in-021)) | file |

How each one is computed:

- **Closed / non-manifold.** Edges are counted over every face's corner ring (3 corners for a triangle, 4 for a quad), with vertices merged by exact position, so an unwelded but closed mesh counts as closed. A step between two corners at the same position (a zero-length edge) is skipped. A face folded back over an edge, such as (a, b, b), uses that edge twice. Faces with out-of-range vertex indices are skipped here (openNURBS validity reports them). A mesh whose edges all have two faces must also enclose some volume: faces are joined into connected pieces across shared edges and given one consistent winding per piece (a face stored with the other winding is turned, so a closed box with one flipped face still counts as closed), and a piece whose enclosed volume is at most 1e-12 of its bounding-box diagonal cubed is reported as not closed, with the message "Mesh is not closed (its faces enclose no volume: faces lie on top of each other, as in a doubled open surface)." This catches an open surface whose faces are doubled, such as a quad plus the two triangles that cover it, or two copies of one face in either winding, which use every edge twice. This is computed in Python rather than with openNURBS `IsClosed` because `IsClosed` gave different answers on rhino3dm 8.35 and 9.2 for the same degenerate mesh. Not limited by `max_faces`.
- **Degenerate faces.** For each corner triple (one for a triangle; abc, bcd, cda and dab for a quad, which covers both diagonals) the tool computes the triangle's height divided by its longest edge. If that ratio is at most `degenerate_relative_area` (default `4e-6`) for any triple, the face is degenerate. The test is relative, so it does not depend on model units or tolerance: a triangle whose longest edge is 10 mm is flagged when its height is at most 0.00004 mm, one whose longest edge is 1000 mm at 0.004 mm. Repeated corners are always flagged. A self-crossing ("bow-tie") quad is not flagged.
- **Duplicate faces.** Two faces are duplicates when they have the same number of corners and the same set of corner positions, whatever the orientation, start corner or vertex indices (an unwelded copy is a duplicate). A triangle never duplicates a quad. Three identical faces give `count` 2: every face after the first in a group is counted, and `faces` lists those later faces.
- **Short edges.** Each distinct edge (by position, so an unwelded seam is one edge) is measured once. An edge is short when its length is strictly less than the limit; an edge between two different vertices at the same position has length 0 and is reported as "(zero length)". The limit is the model absolute tolerance × `short_edge_factor` (default 1.0), or `short_edge_length_mm` converted to model units when that key is set. `measured` is the shortest edge and the message gives the midpoint of that edge. This is a different rule from the Brep `short_edges` rule used by the `revit` profile.
- One finding per mesh and rule, not one per face. The message names up to 3 faces and the position of the first one; JSON `faces` holds up to 10 indices. Indices are positions in the mesh's face list as rhino3dm reads it (triangles and quads; ngons are not looked at as ngons).

`[rules.mesh]` keys (all optional in an office profile; the built-in profiles in [src/inspect3dm/profiles/](src/inspect3dm/profiles/) list them):

| Key | Default | Effect |
|---|---|---|
| `enabled` | `false` (`true` in strict) | Turns all mesh checks on or off. |
| `severity` | `"warning"` (`"error"` in strict) | Severity of closed, non-manifold, degenerate and duplicate findings. |
| `require_closed`, `require_manifold` | `true` | Closed and non-manifold checks. |
| `check_degenerate_faces`, `check_duplicate_faces`, `check_short_edges` | `true` | Each face-level check. |
| `degenerate_relative_area` | `4e-6` | Height / longest-edge ratio at or below which a face is degenerate. |
| `short_edge_factor` | `1.0` | Short-edge limit as a multiple of the model absolute tolerance. |
| `short_edge_length_mm` | not set | Fixed short-edge limit in millimeters; replaces the tolerance-based limit. Needs model units. |
| `short_edge_severity` | `"warning"` | Severity of `mesh_short_edges`. It is a warning by default, also in strict, because the limit is our choice, not Rhino's. |
| `max_faces` | `1000000` | Meshes with more faces get `mesh_checks_skipped` instead of the degenerate, duplicate and short-edge checks. A 1,000,000-quad mesh took about 14–21 s for a whole strict inspection in our Linux test runs. |

Example: one millimeter-unit mesh with a duplicated quad, a triangle whose three corners lie on a line, and a triangle with a 0.0005 mm edge (absolute tolerance 0.001 mm), checked with `--profile strict`. Output from rhino3dm 8.35.0; rhino3dm 9.2.0b2 gives the same findings.

```text
| Severity | Rule | Object ID | Type | Layer | Message |
|---|---|---|---|---|---|
| Error | mesh_not_closed | bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf | Mesh | Mesh | Mesh is not closed (it has naked edges). |
| Error | mesh_non_manifold | bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf | Mesh | Mesh | Mesh is non-manifold (an edge is shared by more than two faces). |
| Error | mesh_degenerate_faces | bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf | Mesh | Mesh | Mesh has 1 degenerate face (zero area or repeated corners): face 2. At (20, 0, 0). |
| Error | mesh_duplicate_faces | bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf | Mesh | Mesh | Mesh has 1 duplicate face (same corner positions as another face): face 1 duplicates face 0. |
| Warning | mesh_short_edges | bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf | Mesh | Mesh | Mesh has 1 edge shorter than the model tolerance of 0.001 millimeters; shortest 0.0005 millimeters at (0, 10.00025, 0). |

Next steps in Rhino: CheckMesh, MeshRepair, Check, CullDegenerateMeshFaces, ExtractDuplicateMeshFaces.
```

Two of the five findings in the JSON report (excerpt, `faces` list folded onto one line):

```json
{
  "severity": "error",
  "rule": "mesh_duplicate_faces",
  "object_id": "bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf",
  "object_type": "Mesh",
  "layer": "Mesh",
  "message": "Mesh has 1 duplicate face (same corner positions as another face): face 1 duplicates face 0.",
  "certainty": "certain",
  "count": 1,
  "faces": [1]
},
{
  "severity": "warning",
  "rule": "mesh_short_edges",
  "object_id": "bc1fcd57-33a0-5e42-9f73-5cfe08b8a8bf",
  "object_type": "Mesh",
  "layer": "Mesh",
  "message": "Mesh has 1 edge shorter than the model tolerance of 0.001 millimeters; shortest 0.0005 millimeters at (0, 10.00025, 0).",
  "measured": 0.0005,
  "threshold": 0.001,
  "units": "millimeters",
  "certainty": "certain",
  "count": 1
}
```

With `max_faces = 1` the same mesh gives the closed and non-manifold errors plus `{"severity": "info", "rule": "mesh_checks_skipped", ..., "message": "Mesh has 4 faces, above the limit of 1 for degenerate-face, duplicate-face and short-edge checks; raise [rules.mesh] max_faces to check it.", "count": 4}`.

Fixing what the mesh checks find (in Rhino; the tool never changes the file):

- **Degenerate faces / zero-length edges:** `CullDegenerateMeshFaces` removes zero-area faces and zero-length edges. Run `Check` on the mesh afterwards. If the face is only very thin (see Known issues), decide whether it matters for your use before deleting it.
- **Duplicate faces:** `ExtractDuplicateMeshFaces` separates the duplicates from the mesh; delete them if they are not wanted. Duplicates often also cause `mesh_non_manifold` (an edge shared by the original, the copy and a neighbour).
- **Short edges:** use the face and position in the message to find the edge. `CollapseMeshEdge` merges an edge's two vertices; for zero-length edges, `CullDegenerateMeshFaces`. If the edges are fine for your purpose, raise or lower the limit with `short_edge_factor` or `short_edge_length_mm`, or set `check_short_edges = false`.
- **Not closed / non-manifold:** `CheckMesh` and the `MeshRepair` panel in Rhino. A mesh that only looks open because of tiny gaps between vertices that should be shared needs welding or filling in Rhino; this tool does not weld by tolerance.
- **`mesh_checks_skipped`:** raise `max_faces` in a profile if you can afford the time, or check that mesh in Rhino.

## Checking files for Revit

```text
3dm-inspect model.3dm --profile revit
3dm-inspect exports/ --profile revit --format json --fail-on error
```

The `revit` profile looks for problems that are commonly reported when Rhino geometry goes into Revit (3DM import, or DirectShapes and families through Rhino.Inside.Revit). It reads the `.3dm` only. It has not been run against Revit, so treat it as an early warning, not a prediction of what Revit will do.

| Check | Value in the profile | Where the value comes from |
|---|---|---|
| Model units set (not "none") | error | Unitless and mismatched-unit files come up again and again in McNeel forum threads about Revit imports. |
| Brep edges and curves at least ~0.79 mm | 0.79375 mm (1/32 in), error | Revit's API has a fixed short-curve tolerance (`Application.ShortCurveTolerance`), and curve creation rejects anything shorter. Autodesk's API reference does not print the value; **the 1/32 in figure comes from Autodesk forum posts and a developer blog**, not from primary documentation. Change it with `min_length_mm` if your Revit reports something different. |
| Lengths within 10% above that minimum | warning | Heads-up band, `near_band = 0.10`. |
| Absolute tolerance no coarser than 1/10 of the short-curve tolerance | 0.079375 mm, warning | A rule of thumb repeated in secondary sources. No primary McNeel or Autodesk source has been found, so it is a warning, not an error. |
| Object within 10 miles of the origin | 16.09 km, warning | Autodesk Revit Help, "About the Maximum Distance Limit". |
| Whole model spans less than 20 miles | 32.19 km, warning | Autodesk Revit Help, "Geometry in the File Has Extents Greater Than 20 Miles (33km)" and "Graphics Issues after Linking or Importing CAD". |
| Invalid objects | error | Revit rejects invalid NURBS and falls back to mesh (Rhino.Inside.Revit guide, "Rhino to Revit"). Same openNURBS check as the default profile. |

Every value can be changed. Write a profile that extends `revit` and lists only what you change; see [examples/revit-office-profile.toml](examples/revit-office-profile.toml):

```toml
[profile]
name = "revit-office"
extends = "revit"

[rules.short_edges]
min_length_mm = 0.8        # what `app.ShortCurveTolerance` reports in your Revit, converted to mm
include_curves = false     # only Brep edges; loose curves are not sent to Revit here

[rules.extents]
severity = "error"         # make stray far-away objects fail the CI gate
```

Not checked yet: meshes (Revit handles them separately), SubD, block instances (placed blocks are not expanded: geometry inside a block definition is checked once, where the definition stores it, not at each placed instance, so `extents` does not see where instances are placed), and Revit's limits on very large or very small solids. If you can open a model in both Rhino and Revit and compare the results, please report them in an issue.

Sources (accessed 2026-11-13 and 2026-11-15):
- Autodesk, About the Maximum Distance Limit: https://help.autodesk.com/cloudhelp/2027/ENU/Revit-Troubleshooting/files/GUID-3F79BF5A-F051-49F3-951E-D3E86F51BECC.htm
- Autodesk, Geometry in the File Has Extents Greater Than 20 Miles (33km): https://help.autodesk.com/cloudhelp/2027/ENU/Revit-Troubleshooting/files/GUID-D30C39FF-3A53-47DE-8E9E-11B2AB808A07.htm
- Autodesk, Graphics Issues after Linking or Importing CAD: https://help.autodesk.com/cloudhelp/2027/ENU/Revit-Troubleshooting/files/GUID-FF308831-85AF-4B29-A694-184CD15FC665.htm
- Autodesk Revit API forum, "How to avoid the 0.8mm pitfall in Revit?" (forum, not primary): https://forums.autodesk.com/t5/revit-api-forum/how-to-avoid-the-0-8mm-pitfall-in-revit/td-p/12985636
- Autodesk developer blog, "DirectShape Performance and Minimum Size" (blog, not primary): https://blog.autodesk.io/directshape-performance-and-minimum-size/
- Rhino.Inside.Revit guide, Rhino to Revit: https://www.rhino3d.com/inside/revit/1.0/guides/rhino-to-revit
- McNeel Discourse, "Edge tolerance problem Rhino.Inside Revit": https://discourse.mcneel.com/t/edge-tolerance-problem-rhino-inside-revit/118712

## 3dm-handover (new in 0.3.0)

`3dm-handover` inventories a `.3dm` file before you send it to Revit (or to someone who will). It reports document units and tolerances, the model bounding box against Autodesk's published 10-mile and 20-mile limits, and counts of model objects by type, including how many Breps and Extrusions openNURBS considers closed (`IsSolid`) and how many meshes are closed by the same edge-count definition as `3dm-inspect` 0.2.1. Geometry stored inside block definitions is counted separately and is not included in the extents.

It is an inventory, not a pass/fail import test. It does not run Rhino or Revit. Closed/open labels can differ from Rhino's Check command and from what Revit accepts on import. A clean report does not mean Revit will import the file. For short-curve, validity and the other `revit` profile rules, run `3dm-inspect --profile revit`.

```text
python -m pip install ./inspect3dm
3dm-handover model.3dm
3dm-handover model.3dm --json
3dm-handover model.3dm --fail-on warning
```

`--fail-on` defaults to `error` (currently only unset units). Distance and coarse-tolerance flags are `warning`. Open solids, open meshes, and "no closed solids" are `info` and never fail the default run. Missing or unreadable input exits 2. `--version` prints `3dm-handover 0.3.0 (rhino3dm …)`.

Tolerance guidance comes from the [Rhino.Inside.Revit geometry guide](https://www.rhino3d.com/inside/revit/1.0/guides/rir-grasshopper) (0.1 mm, 0.0001 m, 0.006 in, 0.0005 ft; other units use 0.1 mm converted). Distance limits come from Autodesk Revit 2026 Help, [About the Maximum Distance Limit](https://help.autodesk.com/cloudhelp/2026/ENU/Revit-Troubleshooting/files/GUID-3F79BF5A-F051-49F3-951E-D3E86F51BECC.htm). Both are also listed under [Checking files for Revit](#checking-files-for-revit).

This command has been tested on synthetic `.3dm` files on Linux, against rhino3dm 8.35.0 and the 9.2.0b2 pre-release. It has not been run in Rhino or Revit, and no file saved by Rhino itself has been checked.

## Write an office profile

A profile is a TOML file. List only what you change; everything else comes from `extends` (`default` unless you say `strict` or `revit`). See [examples/office-profile.toml](examples/office-profile.toml):

```toml
# Example office profile for 3dm-inspect.
# Use with:  3dm-inspect exports/ --profile examples/office-profile.toml
# Only the keys you list here change; the rest come from `extends`.

[profile]
name = "example-office"
extends = "default"

[rules.document]
allowed_units = ["millimeters", "meters"]
absolute_tolerance_min = 0.001
absolute_tolerance_max = 0.01
angle_tolerance_min_degrees = 0.1
angle_tolerance_max_degrees = 2.0

[rules.mesh]
enabled = true            # meshes must be closed and manifold
severity = "warning"

[rules.layers]
# AIA-style names such as A-WALL or A-WALL-EXTR (each layer level is checked).
name_pattern = '^[A-Z]-[A-Z0-9]+(-[A-Z0-9]+)*$'
flag_objects_on_default_layer = true
```

```text
3dm-inspect exports/ --profile examples/office-profile.toml
```

Since 0.2.1, `enabled = true` under `[rules.mesh]` also turns on the degenerate-face, duplicate-face and short-edge checks; switch them off one by one with `check_degenerate_faces`, `check_duplicate_faces` or `check_short_edges` (see [Mesh checks](#mesh-checks-new-in-021)).

The built-in profiles are in [src/inspect3dm/profiles/](src/inspect3dm/profiles/) and list every key. A profile with a typo, an unknown key, a bad regular expression, a minimum above its maximum, or invalid TOML stops the run with a specific message and exit 2.

## rhino3dm 9 status

The dependency pin stays `rhino3dm>=8,<9`, so `pip` installs rhino3dm 8.x. Every `rhino3dm` call whose shape changed in 9.x goes through one feature-detecting module, and the automated test suite also passes against the `rhino3dm` 9.2.0b2 pre-release on Linux, as well as with 8.35.0. That is the only Rhino 9 testing: nothing has been verified in Rhino 9 or in any Rhino application, and no file saved by Rhino 9 itself has been checked. Reports under 9.x can differ from 8.x: for example, a Rhino 9 file read with 9.x gets no `archive_newer_than_reader` finding.

### Known issues in 0.2.1

- A file whose header has been damaged to an archive version that no Rhino writes (for example 99) can be read as an almost empty model and reported as `pass` with 0 objects, exit 0.
- For a very short unreadable file (header only), the JSON `file` block has `archive_version` `null` under rhino3dm 8.x but a value under 9.x, and only 9.x prints the "File format" line.
- Mesh checks: `mesh_degenerate_faces` uses a relative test (height / longest edge), so a very long, very thin face is reported as degenerate (error in strict) even when it is thicker than the model tolerance, for example a 1000 mm × 0.003 mm triangle in a model with a 0.01 mm tolerance. If such faces are intended, lower `degenerate_relative_area` in a profile, or set `check_degenerate_faces = false`.
- Mesh checks: an edge whose computed length is a rounding error below the short-edge limit is reported, and the message can then show the shortest edge equal to the limit ("shorter than the model tolerance of 0.01 millimeters; shortest 0.01 millimeters"). An edge running from x = 0.1 to x = 0.11 mm with a 0.01 mm tolerance is an example.
- Mesh checks: a mesh with no faces gets "Mesh is not closed (it has naked edges)" in addition to the openNURBS validity error.
- Mesh checks run on geometry stored inside block definitions, once, as for the other rules, but the findings look like findings on model objects (the definition object's ID and layer, nothing marking it as block-definition geometry), and a definition that is never placed is still checked and can fail `strict`.

## Report issues and license

This tool is part of [LIMEN Labs Public](https://github.com/limenlabsdev/LIMENLABSPUBLIC). Open an issue there with the command you ran, the `3dm-inspect --version` line, and the report. Attach a model only if you are allowed to share it. Feedback is especially welcome from computational designers who can test on Windows or macOS, or compare results with Rhino's Check command.

License: MIT. See [LICENSE](LICENSE). `rhino3dm` is McNeel's, under the MIT license.

## Development

From the repository root:

```text
python -m pip install -e "./inspect3dm[test]"
python -m pytest inspect3dm/tests
```

Or from this directory:

```text
python -m pip install -e ".[test]"
python -m pytest
python scripts/make_fixtures.py fixtures-out   # write every test fixture to a folder
python scripts/make_sample.py                  # regenerate samples/sample.3dm (object IDs change)
```

Fixtures are generated with `rhino3dm` by `scripts/make_fixtures.py`; there are no client or third-party models in this repository. See [CHANGELOG.md](CHANGELOG.md) for what changed in each version.

---

Validity is checked with openNURBS (via rhino3dm) and may differ from Rhino's Check command. This report does not repair models and is not a substitute for Check or for your own review.
