# Changelog

## 0.3.0 (unreleased)

Added
- `3dm-handover`, a second command in this package. It inventories one `.3dm` for a Rhino-to-Revit handover: units, absolute and angle tolerances, model-object extents against Autodesk's 10-mile / 20-mile limits, object counts by type (closed vs open for Breps, Extrusions and meshes), block-definition object counts, and flags. Closed/open uses openNURBS `IsSolid` for Breps and Extrusions, and the same mesh edge-count definition as 0.2.1 (not `Mesh.IsClosed`). Flags: `units_unset` (error), `far_from_origin` and `large_extent` (warning, Autodesk Revit 2026 Help), `tolerance_coarser_than_guide` (warning, Rhino.Inside.Revit geometry guide), plus `info` flags for unmeasured extents, open solids, open meshes, and no closed solids. `--json`, `--fail-on error|warning|never` (default `error`), `--version`. It does not run Rhino or Revit; a clean report is not an import guarantee. Short-curve and validity checks stay in `3dm-inspect --profile revit`. Tested on synthetic files on Linux only.


## 0.2.1 (2026-11-28)

Changed
- The `strict` profile (and any profile that enables `[rules.mesh]`) runs new mesh face checks, and `mesh_not_closed` uses a new definition (see Fixed). A file that passed `strict` in 0.2.0 can fail it in this version. The `default` and `revit` profiles do not enable `[rules.mesh]`.
- rhino3dm 9.x readiness: every rhino3dm call that changed shape in 9.x goes through a small feature-detecting module (`_rh.py`). The dependency pin stays `rhino3dm>=8,<9`; 9.x is pre-release.
- A check that cannot be evaluated on an object (validity, extents bounding box) is now reported as an `info` finding with rule `tool_error` instead of being skipped silently. Under rhino3dm 9.2 the previous code would have dropped every openNURBS validity message and every bounding box without a word. `info` findings never count as errors or warnings and never change the exit code.

Added
- Archive provenance: each file in the report now says which Rhino version wrote it (`File format: Rhino 8 (archive version 80).`), plus "Created by" / "Last edited by" when the file records them. The version is read from the file header first, so it is reported even when the full read fails. JSON gains a per-file `file` block (`archive_version`, `rhino_version`, `created_by`, `last_edited_by`) and a top-level `schema_version` (`"1.1"` for this change; `"1.2"` with the mesh checks below; earlier reports had no field and count as 1.0). Additive only.
- Mesh face checks modelled on Rhino's mesh Check categories (only when `[rules.mesh]` is enabled, i.e. the strict profile): `mesh_degenerate_faces` (zero area within floating-point resolution, i.e. height <= `degenerate_relative_area` (4e-6) x longest edge, or repeated corners; quads test all four corner triples) and `mesh_duplicate_faces` (same corner positions as another face, any orientation, welded or not). One finding per mesh with a face count, not one per face. Meshes above `max_faces` (1,000,000) get one `info` finding `mesh_checks_skipped` instead of the face and edge checks. New `[rules.mesh]` keys: `check_degenerate_faces`, `check_duplicate_faces`, `degenerate_relative_area`, `max_faces`. Also `mesh_short_edges`: mesh edges shorter than the model absolute tolerance x `short_edge_factor` (1.0), or than `short_edge_length_mm` when set; zero-length edges (two vertices at one position) included; `warning` by default in every profile (`short_edge_severity`) because the threshold is ours; `info` `mesh_short_edges_skipped` when the tolerance is 0 or the mm limit cannot be converted. Keys: `check_short_edges`, `short_edge_factor`, `short_edge_length_mm`, `short_edge_severity`. This is a different rule from the Brep `short_edges` rule. Thresholds are ours and have not been compared with Rhino's Check on a Rhino host. JSON findings may carry `count` and `faces` (up to 10 face indices); `schema_version` is `"1.2"` (additive only). Reference, examples and fixes: README [Mesh checks](README.md#mesh-checks-new-in-021).
- `archive_newer_than_reader` `info` finding when the file is newer than the installed rhino3dm (for example a Rhino 9 file read with rhino3dm 8): objects or data types added in the newer Rhino may be skipped or misread. Never an error and never changes the exit code.

Tests
- Fake-based tests for both API shapes; fixture script works under rhino3dm 8 and 9. `INSPECT3DM_FIXTURES=<folder>` runs the suite on fixtures built earlier (rhino3dm 9.2.0b0/b1 cannot set `ModelUnitSystem` from Python).
- Committed fixture `tests/data/line_v9.3dm` (one line, archive version 90, written by rhino3dm 9.2.0b1 with `scripts/make_v9_fixture.py`) so the rhino3dm 8 run exercises a Rhino 9 archive. Not a file saved by Rhino 9 itself.
- The test suite passes with rhino3dm 8.35.0 and, as automated tests only, against the rhino3dm 9.2.0b2 pre-release on Linux (synthetic fixtures; under 9.x one test, the README sample-output check, is skipped). Not verified in Rhino. The pin stays `rhino3dm>=8,<9`.

Fixed
- Geometry stored inside block definitions is no longer counted as model objects. rhino3dm lists it in the object table, so a file with one placed block whose definition holds one curve reported "2 objects"; it now reports "1 object". The definition geometry is counted separately: a new JSON key `block_definition_objects` (additive; `object_count` keeps its name) and, when it is not zero, a separate Markdown line. Rules still check definition geometry, as before.
- Mesh checks read vertex positions in double precision (`Vertices.ToPoint3dArray()`). `Vertices[i]` returns the float32 copy, so `mesh_non_manifold` could merge distinct vertices of a mesh far from the origin and miscount shared edges.
- Object types in findings come from `_rh.geometry_type_name`, so a placed block is `InstanceReference` on rhino3dm 8.x and 9.x (9.x names the class `InstanceReferenceGeometry`).
- `mesh_not_closed` no longer uses openNURBS `Mesh.IsClosed`, which disagreed between rhino3dm 8.35 (not closed) and 9.2 (closed) for a closed mesh with one extra face folded back over an edge. "Closed" is now computed from the same position-merged edge counts as `mesh_non_manifold`: every edge used by exactly two faces. A mesh whose edges all have two faces must also enclose some volume, so an open surface whose faces are doubled (two copies of a face in either winding, or a quad plus the two triangles that cover it) is reported as not closed, with its own message, even above `max_faces`; a closed mesh with a face stored in the other winding still counts as closed. Same finding id; the message for naked edges is unchanged. An exception while counting edges gives one `tool_error` `info` finding instead of a crash.

Known issues
- See "Known issues in 0.2.1" in the [README](README.md#known-issues-in-021).

## 0.2.0 (2026-11-15)

Added
- Built-in `revit` profile (`--profile revit`) that checks a `.3dm` against known Revit import limits before the file leaves Rhino. It does not run Revit and has been tested on synthetic files only.
- `short_edges` rule: Brep edges (Extrusions via their Brep form) and, optionally, loose curve segments shorter than `min_length_mm` (default 0.79375 mm, about 1/32 in; that value comes from Autodesk forum and blog posts, not primary documentation, and is configurable). Lengths are bracketed between a sampled-chord lower bound and a control-polygon upper bound and labelled `certain`, `uncertain`, or `near_threshold`. Edges that cannot be read are reported as `short_edges_unmeasured`.
- `extents` rule: objects farther than 10 miles (16.09 km) from the world origin and models whose bounding-box diagonal exceeds 20 miles (32.19 km), per Autodesk Revit Help.
- Unit-aware document tolerance keys `absolute_tolerance_min_mm` / `absolute_tolerance_max_mm` and a separate `tolerance_severity`.
- `mm_rules_skipped` warning when mm-based rules cannot run because the model has no units.
- JSON findings from the new rules carry `measured`, `threshold`, `units`, and `certainty`.
- `--list-profiles` option.
- `examples/revit-office-profile.toml`, 10 new synthetic fixtures in `scripts/make_fixtures.py`, and tests for the new rules and length bounds.

Unchanged
- `default` and `strict` profiles: Markdown and JSON reports are identical to 0.1.0 (apart from the version number) on all 23 fixtures.
- Exit codes, report layout, and v0.1 finding fields.

Not included
- No PyPI or Food4Rhino release. No CI workflow in this repository yet.

## 0.1.0 (2026-11-12)

- First public release: headless inspector for `.3dm` files with `default` and `strict` profiles (validity, units and tolerances, meshes, layers), Markdown and JSON reports, and CI exit codes.
