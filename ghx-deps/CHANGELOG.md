# Changelog

## Unreleased

- New command: `ghx-scripts` lists the script components of a `.ghx` or `.gh` by component type (Python 3, IronPython 2 and C# Script from Rhino 8+, GhPython, legacy C#; renamed user objects included; clusters at any depth), the package references in their source (pip incl. git URLs and other indexes, PEP 723, NuGet, Yak, assemblies, wheels, env/venv), Trigger timers, Hops and Expression components, without running anything. Text, JSON (`ghx-scripts/1`) or Markdown; `--show-code`, `--extract DIR`, `--fail-on`. Each script component's saved `Locked` (disabled) and `Hidden` (preview off) flags are reported when the file has them (JSON `locked` / `hidden`, `"not read"` when absent; the file-level `enabled_state` is `"per component"`). An unreadable file or cluster exits 2. It is an inventory, not a judgement of whether code is harmful.
- `ghx-deps` and `ghx-deps-diff` read binary `.gh` files with a best-effort reader (standard library only, GH_IO is not used). A `.gh` is read completely or reported as not read (exit 2) with the reason and a hint to save as `.ghx`; there is no partial result. Before, every `.gh` was reported as not read.
- The file format is detected from the first bytes instead of the file name. A `.ghx` that is really binary is read as `.gh`, and a `.gh` that is really XML is read as `.ghx`, each with a warning.
- JSON: each file entry gains `source_format` (`"ghx"` or `"gh"`) and `warnings`; `.gh` entries also gain `reader` (`best_effort: true`). Existing keys and `schema_version` are unchanged. Markdown marks `.gh` files as read with the best-effort reader and lists warnings.
- Python API: `Manifest` gains `source_format` and `warnings`; `read_definition(path, allow_gh=False)` and the new `load_definition()`; module `ghxdeps.ghio_binary` with `read_gh_tree()` and `Limits`.
- `ghx-groups`, `ghx-notes`, `ghx-wires` and `ghx-sliders` still read `.ghx` only.
- Clusters (`.gh` and `.ghx`): `ghx-deps` and `ghx-deps-diff` now open each cluster's stored definition, including clusters inside clusters, with the same reader and limits (depth 16, 10,000 clusters, shared size and item totals). Plug-in libraries recorded only inside a cluster are merged into the library list (JSON `"cluster_only": true`, only when true), so the allowlist, `--installed`, `--yak`, `--fail-on` and `ghx-deps-diff` see them; absolute file paths inside clusters are merged into `file_references`. New JSON key `cluster_scan` per file; `ghx-deps-diff` reports `cluster_component` changes. Existing keys keep their meaning.
- **Behaviour change:** a cluster that cannot be opened makes the file "not read" (exit 2) instead of being ignored. This includes a `ClusterDocument` item with a type code other than 20 in a `.gh` or `.ghx`, and in a `.ghx` one with no `<stream>` data; one without a `type_code` attribute is read as a byte array. `--no-clusters` restores top-level-only reading.
- Docs: known issues for clusters (renamed clusters with `--no-clusters`, plug-in versions inside clusters, same plug-in under another name), comparing files whose clusters can't be opened, and what to include when reporting a `.gh` that isn't read.
- Docs: `ghx-scripts` usage examples, exit codes, what each `--fail-on` condition checks, the JSON `ghx-scripts/1` fields, `--extract` file names and partial output, supported component types and Python versions, what was not checked in Rhino, and three known issues. SECURITY.md now describes the binary `.gh` reader and `--extract`; the bug-report template lists `ghx-sliders` and `ghx-scripts`.
- The default limit on items and chunks in a `.gh` is 1,000,000 in total (was 5,000,000), shared by all clusters; the largest public sample we have has about 30,000.

## 0.2.1 (2026-11-29)

- New command: `ghx-sliders` lists the nickname, instance ID, saved value, minimum and maximum of each top-level Number Slider in a `.ghx`. Numeric fields stay strings. Missing fields are null in JSON and `?` in text. Cluster interiors are not read. Tested against a committed fixture that follows the public GH_IO XML layout of that component (not a file saved by Grasshopper itself).


## 0.2.0 (2026-11-28)

- New commands: `ghx-deps-diff` (dependency changes between two revisions), `ghx-groups` (canvas groups and members), `ghx-notes` (Panel and Scribble text) and `ghx-wires` (wire endpoints). They report the package version through `ghx-deps --version` only.
- `--yak`: report which plug-ins a definition records publish a build for a target Rhino major (default 9) on the Yak package server. Matching is by plug-in Id, then exact name; nothing is guessed. Statuses describe published builds, not tested compatibility. Network use is opt-in; responses can be cached (`--yak-cache`) and replayed offline (`--yak-offline`).
- `--installed FILE`: offline pre-open check of a definition's plug-ins against a list of installed ones.
- `--fail-on not-allowed|missing|not-found|no-rhN-build`. Existing exit codes are unchanged. A lookup failure that affects a requested condition exits 2.
- JSON: `schema_version` "1.1" and a `readiness` object, only when the new options are used.
- Grasshopper 2 `.ghz` files: folder scans used to skip them silently; they are now listed as not read (exit 2) with a plain reason. The zip's entries are listed (nothing is extracted) and the report says whether `Requirements.root` is present and that it was not parsed. JSON error entries for them add a `container` object; other error entries are unchanged. A zip file named `.ghx` gets the same message instead of "not valid XML". The same reason appears in `ghx-deps-diff`, `ghx-groups`, `ghx-notes` and `ghx-wires`.
- `--yak`: a library with the null Id is never searched by Id; if its name is not a bundled one, the exact-name lookup still runs.
- **Stricter (behaviour change):** libraries recorded with the null Id (`00000000-…`) and no name, such as GhPython, are now told apart by assembly name. The allowlist and `--installed` match a library by name, assembly name or Id, and the null Id in a list matches nothing (a note on stderr says to list the assembly name instead). Before, listing the null Id allowed every such library, and two of them could merge into one readiness record, so `--fail-on missing` could pass for a plug-in that wasn't installed. Reports show the assembly name where the library name is empty.
- List files (`--allowlist`, `--installed`) saved with a byte-order mark are read as UTF-8, UTF-16 or UTF-32, so files written by Windows PowerShell 5.1 (`>`, `Out-File`) work. A file that is not valid text exits 2 with a message instead of a traceback.
- `--yak`: HTTP protocol errors are retried and then reported as `lookup_failed` (exit 2 when a `--fail-on` condition depends on it) instead of a traceback; responses over 8 MiB or with invalid or too deeply nested JSON fail without retry; redirects to another host or from https to http are not followed; only responses with the expected shape are cached, and cached entries are checked again when read.
- `--yak-cache` must be a writable directory (and must exist with `--yak-offline`); `--yak-max-age` must be a finite number of hours, 0 or more; `--yak-source` must be an `https://` (or `http://`) URL with a host; `--target-rhino` must be 1–99. Bad values exit 2.
- New readiness status `no_builds` (versions listed, none with a downloadable build). Versions without builds are ignored when classifying. Readiness records gain `assemblies`.
- `.ghz` / zip error entries gain `container.entry_count_capped`; the message says "at least 100000 entries" when the count was capped.
- `--help`: `--allow`, `--allowlist` and `--installed` say that assembly names are accepted; `--yak-max-age` says it is not applied with `--yak-offline`.
- `.ghz` / zip: the central directory is read one record at a time instead of loaded whole, so memory use no longer grows with the number of entries; reading stops after 100000 file entries. An end-record signature inside the zip comment is no longer mistaken for the end record.

## 0.1.0 (2026-11-15)

- First public release: a dependency manifest for Grasshopper `.ghx` files listing recorded plug-in libraries, components, script components, clusters, and absolute file paths. It produces Markdown and JSON, and an allowlist can fail a CI build.
- Reads `.ghx` (XML) only; binary `.gh` is not supported. Tested on synthetic `.ghx` files on Linux only.
