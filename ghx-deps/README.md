# ghx-deps

> **v0.3.0, alpha.** Part of [LIMEN Labs Public](https://github.com/limenlabsdev/LIMENLABSPUBLIC). The test suite uses synthetic files and runs on Linux (Python 3.10 to 3.14). Version 0.3.0 was not run on Windows or macOS, or next to Rhino or Grasshopper. For 0.2.x, on Windows, the dependency comparison was also checked against the original and fixed [Simple Tent definitions](https://github.com/jhorikawa/GrasshopperHowtos/tree/162e1ce72a5587dc797ae9cc8a721eae6401fab2/0096%20Simple%20Tent), [Speckle sample](https://github.com/specklesystems/GrasshopperAsyncComponent/blob/6a379d9d4f3e13f99347d9af994f63a4295cc4cf/SampleGhFile.ghx), and [McNeel component-data definition](https://github.com/mcneel/rhino.inside-revit/blob/d61a17e79608be620d7d1f5b41059ffe058eafd7/docs/update_components_data.ghx).

`ghx-deps` reads Grasshopper definitions without Rhino and lists what each one needs: the plug-in libraries recorded in the file (name, version, author, Id), the components it uses (by name and type GUID), any script components, clusters, and absolute file paths baked into the definition. It reads the XML form (`.ghx`) and, with a best-effort reader, the binary form (`.gh`); see [Binary `.gh` files](#binary-gh-files-best-effort). From Grasshopper 2 `.ghz` files (Rhino 9) it lists only the plug-in requirements the file records; see [Grasshopper 2 `.ghz` files](#grasshopper-2-ghz-files-plug-in-requirements). Point it at one file or a whole project folder. It prints Markdown or JSON. With an **allowlist** it becomes a CI gate that fails when a definition needs a plug-in your office hasn't approved.

It uses the Python standard library only. Grasshopper, Rhino, and GH_IO.dll are not needed or loaded, and files are never modified. ghx-deps is not affiliated with or endorsed by Robert McNeel & Associates; Rhino, Rhinoceros and Grasshopper are their trademarks.

## Install (from a checkout)

```text
python -m pip install ./ghx-deps         # Python 3.10+; no dependencies
python -m pip install -e "./ghx-deps[test]" && python -m pytest ghx-deps/tests
```

## Use

```text
ghx-deps facade.ghx
ghx-deps facade.gh
ghx-deps project.ghz
ghx-deps definitions/ --format json --output deps.json
ghx-deps definitions/ --allowlist office-plugins.txt
ghx-deps facade.ghx --allow MeshKit --allow bbbbbbbb-0000-4000-8000-000000000002
```

An allowlist is a text file with one library name, assembly name or library Id per line. `#` starts a comment, and matching ignores case. An empty allowlist means "core Grasshopper only". Some definitions record a library with the null Id (`00000000-0000-0000-0000-000000000000`) and no name (GhPython does); list those by assembly name (e.g. `GhPython`). The null Id matches nothing. Save the file as UTF-8; UTF-8, UTF-16 and UTF-32 files with a byte-order mark (Windows PowerShell 5.1 `>` / `Out-File` writes UTF-16) are read too.

| Exit code | Meaning |
|---|---|
| 0 | All files read; nothing outside the allowlist (or no allowlist given) |
| 1 | All files read; a definition needs a library that is not on the allowlist, or another `--fail-on` condition was hit (see below) |
| 2 | A file could not be read (including a binary `.gh` that the reader could not read completely, and a Grasshopper 2 `.ghz` without a readable `Requirements.root`), bad arguments or an unreadable list file, or a Yak lookup failed for a library that a `--fail-on` condition depends on |

## Rhino 9 readiness and pre-open check (optional)

```text
ghx-deps definitions/ --yak                                   # which plug-ins publish a Rhino 9 build on Yak
ghx-deps definitions/ --yak --fail-on no-rh9-build            # CI: fail unless every plug-in has one
ghx-deps facade.ghx --installed my-plugins.txt --fail-on missing   # offline: are the plug-ins installed?
ghx-deps definitions/ --yak --yak-cache .yak-cache            # cache answers (24 h by default)
ghx-deps definitions/ --yak --yak-cache .yak-cache --yak-offline   # CI with a restored cache, no network
```

**Published builds, not tested compatibility.** `--yak` reports what each plug-in's package *publishes* on the [Yak package server](https://yak.rhino3d.com). A package may load in Rhino 9 without an rh9 build, and an rh9 build may still fail. The report never says "compatible".

**Privacy:** `--yak` is the only option that uses the network. It sends each plug-in's Id and name (and nothing else from your files) to the Yak server in the request URL. No account or token is used. Without `--yak`, nothing leaves your machine.

How a plug-in is matched to a package, first hit wins and nothing is guessed:

1. **id**: a package whose manifest declares the plug-in's Id (`yak build` records it).
2. **name**: a package whose name is exactly the library name, or the assembly name (lower confidence).
3. Otherwise **not_found**, which means "not found on Yak", not "not ready". Many plug-ins are distributed elsewhere.

A library recorded with the null Id (`00000000-0000-0000-0000-000000000000`) is never searched by Id, because that search matches an unrelated package; its name is still matched exactly (step 2).

Statuses are shown for the default target, Rhino 9. With `--target-rhino N` they read `rhN_build` and `rhN_prerelease_only`, and the `--fail-on` condition is `no-rhN-build`.

| Status | Meaning |
|---|---|
| `rh9_build` | A stable version publishes an `rh9_*` distribution (version, Rhino tag and platforms are shown) |
| `rh9_prerelease_only` | Only pre-release versions publish one (`--yak-prerelease` counts them) |
| `any_only` | The newest stable version publishes only `any` distributions; not tested for Rhino 9 |
| `older_only` | No build for the target Rhino is published, only builds for other Rhino versions. Normally these are older ones; with `--target-rhino` below 9, a package that only publishes newer builds is shown this way too |
| `no_builds` | The package lists versions but no downloadable builds |
| `ambiguous` | Several packages declare this Id; all are listed and none is picked |
| `not_found` | No package found by Id or exact name |
| `bundled` | Ships with Rhino (Grasshopper, GhPython, RhinoCodePluginGH, Kangaroo2 Components); not looked up |
| `core` | A Grasshopper 2 `.ghz` plug-in that the file marks as shipped with Grasshopper; not looked up, and it never fails `no-rh9-build` |
| `lookup_failed` | The server could not be reached or gave an unexpected answer after 3 tries |

`--target-rhino 8` reports on another major. `--platform win|mac` says whether that platform has a build.

**`--installed FILE`** uses the allowlist format (one library name, assembly name or Id per line, `#` comments, case-insensitive, the same encodings; the null Id matches nothing) and marks each library installed or not. Libraries that ship with Rhino count as installed. ghx-deps does not discover installed plug-ins itself; write the list by hand or with your own script. This is a cheap check an agent can run before opening a definition, so Grasshopper's missing-plug-in dialog doesn't block an unattended session. It works on `.ghx` and binary `.gh`.

**Exit codes stay as above.** New failures are opt-in with `--fail-on` (repeatable): `not-allowed` (implied by an allowlist), `missing` (needs `--installed`), `not-found` and `no-rh9-build` (need `--yak`; `no-rh9-build` fails for any library whose status is not `rh9_build` or `bundled`). A condition hit exits 1. If a lookup fails for a condition you asked for, the exit code is 2: the check could not be completed, so it does not pass. Without `--fail-on`, `--yak` only reports and failures show in the report. A condition whose option is missing (`--fail-on missing` without `--installed`), or a `no-rhN-build` that doesn't match `--target-rhino`, exits 2 before any file is read.

JSON output gains `"schema_version": "1.1"` and a `readiness` object (target, source, time, note, and one record per library with `status`, `match`, `packages`, `target_build`, `installed`, `used_by`, `error`) only when `--yak` or `--installed` is given. Without them the output is unchanged. Records for Grasshopper 2 `.ghz` plug-ins also have `gh2_id`, `gh2_guid`, `core` and `installed` (always `null`), `installed_note` when `--installed` is given, and `"yak_match": "name"` when `--yak` found a package by the plug-in's display name. Third-party `.ghz` plug-ins have `status` `null` when `--yak` is not given.

The Yak HTTP interface is not formally documented. Every answer is checked for the expected shape, and anything else is reported as `lookup_failed`. Answers over 8 MiB are refused, redirects are followed only within the same server, and only well-formed answers are cached. Each request times out after 15 seconds and is tried up to 3 times; ghx-deps sends at most 4 requests per second and asks for each URL once per run. Requests carry a `ghx-deps/<version>` User-Agent with this repository's URL. `--yak-source URL` points at another server; it must be `https://` (plain `http://` is accepted for local mirrors and tests only).

**Cache and offline runs.** Without `--yak-cache` nothing is written to disk. With it, each answer is stored as one JSON file per request (named by a hash of the URL; it holds the URL, the UTC time it was fetched and the answer) and reused for `--yak-max-age` hours (default 24; `0` always asks the server again). The directory is created if needed and must be writable. `--yak-offline` reads only the cache and never uses the network: the directory must already exist, entries are used **whatever their age**, and a request that isn't cached becomes `lookup_failed` (exit 2 only if a `--fail-on` condition depends on it). To run offline in CI, fill the cache in an online step with the same `--yak-source`, `--target-rhino` and definitions, then restore it. The cache shows which plug-ins your definitions use, so treat it like the definitions themselves.

For a `.ghz` or other zip, ghx-deps first reads the zip's central directory one record at a time and stops after 100000 file entries, so memory use doesn't grow with the archive. Entry names come from the directory record (UTF-8 when the archive marks them so, otherwise cp437); the Info-ZIP Unicode Path extra field isn't used, so the report is the same on every Python version. A damaged directory is reported as "not a readable zip".

## Commands in this package

`python -m pip install ./ghx-deps` installs seven commands. None of them modifies the file or runs anything in it.

| Command | What it reports | Output |
|---|---|---|
| `ghx-deps` | Plug-in libraries, components, script components, clusters and absolute paths; optional allowlist gate | Markdown or JSON |
| `ghx-deps-diff` | Dependency changes between two revisions of a definition | Text lines or JSON |
| `ghx-groups` | Named canvas groups and their direct members | Text outline or JSON |
| `ghx-notes` | Saved Panel and Scribble text | JSON |
| `ghx-wires` | Saved wire endpoints and the objects that own them | JSON |
| `ghx-sliders` | Saved Number Slider nicknames, values and ranges | Text or JSON |
| `ghx-scripts` | Script components (by type), the packages their code asks Rhino to install, timers, Hops and expressions, clusters included; `.ghx` and `.gh` | Text, JSON or Markdown |

`ghx-deps-diff`, `ghx-groups`, `ghx-notes` and `ghx-wires` were added in 0.2.0. `ghx-sliders` is new in 0.2.1. `ghx-scripts` is new in 0.3.0. These extra commands have no `--version` option; `ghx-deps --version` gives the package version. A Grasshopper 2 `.ghz` given to `ghx-groups`, `ghx-notes`, `ghx-wires`, `ghx-sliders` or `ghx-scripts` is still reported as not read (exit 2), with a message that points to `ghx-deps`; `ghx-deps` and `ghx-deps-diff` read its plug-in requirements (see below). `--yak` and `--installed` belong to `ghx-deps` only; `ghx-scripts` has its own `--fail-on` conditions (below).

### Compare two revisions

Install the package as above, then run:

```console
ghx-deps-diff previous.ghx current.ghx
ghx-deps-diff previous.ghx current.ghx --json --check
```

Example, from the synthetic fixtures in `scripts/make_fixtures.py` (a core-only definition against one that adds two plug-ins):

```text
component name="Kit Smooth" id="cccccccc-0000-4000-8000-000000000001": 0 -> 1
component name="Number Slider" id="aaaaaaaa-0000-4000-8000-000000000001": 2 -> 1
component name="Sun Path" id="cccccccc-0000-4000-8000-000000000002": 0 -> 1
library name="MeshKit" id="bbbbbbbb-0000-4000-8000-000000000001" version="2.1.0" assembly_version="2.1.0.0": 0 -> 1
library name="SolarLab" id="bbbbbbbb-0000-4000-8000-000000000002" version="" assembly_version="0.9.3.0": 0 -> 1
```

Each changed record shows its count before and after. A plug-in version change produces two rows, one for the old version and one for the new. Components are grouped by recorded name and type GUID. Absolute file references use the same detection rules as `ghx-deps`, with each distinct path counted once. Reordering components has no effect. Edits to wiring, scripts, or parameter values are outside the comparison unless they also change a recorded dependency.

JSON output is an array of changes, empty when the inventories match. A successful comparison exits 0. With `--check`, changes exit 1. Unreadable or invalid input exits 2 and writes a diagnostic to stderr.

Either side can be a `.ghx` or a binary `.gh` (see [Binary `.gh` files](#binary-gh-files-best-effort)), so you can compare a `.gh` against a `.ghx` of the same definition. Cluster contents are compared too: a changed component inside a cluster shows up as kind `cluster_component`. `ghx-deps-diff` has no `--no-clusters` option, so a revision with a cluster that cannot be opened can't be compared (exit 2). To compare the top level of such files, run `ghx-deps --no-clusters --format json` on each revision and compare the two reports.

Two Grasshopper 2 `.ghz` files are compared by the plug-in requirements they record (see [Grasshopper 2 `.ghz` files](#grasshopper-2-ghz-files-plug-in-requirements)). Example, with two synthetic files written by the test helper `tests/ghz_writer.py` (`sample()`): a third-party plug-in was updated and another one added; the core plug-ins did not change, so they are not listed:

```console
$ ghx-deps-diff before.ghz after.ghz
plugin gh2_id="00000000f40100000000000000000000" name="Example Plugin" core=false: 1.2.3.4 -> 1.3.0.0
plugin gh2_id="00000000f50100000000000000000000" name="Other Tool" core=false: absent -> 2.0.0.0
$ ghx-deps-diff before.ghz after.ghz --check > /dev/null; echo $?
1
```

With `--json`, each change is `{"kind": "plugin", "gh2_id", "gh2_guid", "name", "core", "before", "after"}`, where `before` or `after` is `null` when the plug-in is absent on that side. The text lines show the raw `gh2_id` (32 hex digits, as stored), not the GUID; in the example above, `00000000f40100000000000000000000` is `"gh2_guid": "00000000-01f4-0000-0000-000000000000"` in JSON (see **Ids** under [Grasshopper 2 `.ghz` files](#grasshopper-2-ghz-files-plug-in-requirements)).

### Inspect canvas groups

Use `ghx-groups design.ghx` for a text outline of the groups on the top-level canvas and the components they contain. Add `--json` to get an array of groups, each with its instance ID, nickname and direct members. Nested groups appear as direct references. Each member has its instance ID and the resolved object's name and nickname. A missing reference has a null object. Empty groups are included. A valid definition without groups yields an empty array. The command returns 0 on success or 2 for bad input.

### Canvas notes and wire reports

- `ghx-notes design.ghx` exports the saved text, nickname and instance ID of each top-level Panel or Scribble. Line breaks and empty notes are preserved. For wired panels the text is the saved UserText field, not evaluated upstream data.
- `ghx-wires design.ghx` exports one row per serialized source reference with source and target port IDs, names and owning objects. It reads standalone parameters and the legacy and ParameterData component port layouts. Unknown source IDs remain visible with a null source. It does not traverse cluster interiors or run the solver.

Both commands emit a JSON array to stdout in archive order. Redirect output to a file to keep a report. An empty report is a successful read (exit 0). Unreadable or invalid definitions exit 2 and write a diagnostic to stderr.

### Review slider settings

Run `ghx-sliders design.ghx` to see each top-level Number Slider's nickname, instance ID, saved value, minimum and maximum. The ID distinguishes sliders with the same nickname. Add `--json` for an array in archive order. Numeric fields are strings, so the exact saved text is kept. Missing values appear as null in JSON and as `?` in text. The command reads the saved definition without running it. Sliders inside cluster definitions are outside its scope. It recognises only Grasshopper's built-in Number Slider type (`57da07bd-ecab-415d-9d86-af36d7073abc`), not other slider-like components.

Valid input exits 0, including a canvas with zero sliders. Invalid input exits 2 with a diagnostic on stderr.

### List scripts and package references before opening (`ghx-scripts`)

A definition's script components run as soon as Grasshopper solves it, and Rhino 8/9 Script components install the packages named in their source when they build. `ghx-scripts design.gh` lists, without Rhino and without running anything:

- every script component, found by its **component type**, not its name, at any cluster depth: Python 3, IronPython 2 and C# Script (Rhino 8+), GhPython Script and the legacy C# Script. A script saved under another name, such as a plug-in's user object, is listed with its saved name next to its type. Each entry gives where it is (cluster path), lines, bytes and the SHA-256 of the source, or the linked file path when the source is not embedded, and the component's saved `Locked` (disabled) and `Hidden` (preview off) flags when the file has them (JSON `locked` / `hidden`: `true`, `false`, or `"not read"` when the file has no such item; Grasshopper files we have seen save these items only when they are true, so `"not read"` usually means enabled, but the tool does not assume that). An object of an unknown type that carries script items is listed as `unknown-code` (found by item shape);
- the **package references** in each source, as documented in Rhino's [Script Package References](https://developer.rhino3d.com/guides/scripting/advanced-packages/): `#r:` / `#requirements:`, `#r "pip: …"` (git URLs, `--index-url`, `--extra-index-url`, `--find-links`, `--no-index`, `--editable`), PEP 723 `# /// script` dependencies, `#r "nuget: …"`, `#r "yak: …"`, assembly files, `#wheel:`, and `# env:` / `# venv:`. Each is flagged `git_url`, `custom_index`, `local_path`, `editable`, `no_index` or `unpinned` (no `==` pin) where that applies. A line that starts like a reference but isn't understood is kept as `unrecognised`, so references are over-reported rather than missed. Every line is read, not only a header; a byte-order mark at the start of a source is ignored. PEP 723 entries are flagged `pep723` and may carry extras (`"requests[socks]>=2"`). A line longer than 4,096 characters is not parsed: if it starts like a reference, or is inside a `# /// script` block, it is listed as `unrecognised` with the flag `line_too_long`;
- Trigger timers (interval, number of targets), Hops components (definition location, URL or path) and Expression components.

```text
ghx-scripts 00_install.ghx                                   # text report
ghx-scripts definitions/ --format json > scripts.json        # every .ghx and .gh in the folder, recursively
ghx-scripts definitions/ --format md > scripts.md
ghx-scripts design.gh --extract review/                      # write the embedded sources to review/
ghx-scripts definitions/ --fail-on packages --fail-on hops   # CI: exit 1 if a file asks for a package or calls Hops
```

There is no `--output` option; redirect standard output to keep a report. A folder is searched recursively. The report lists the `.ghx` files (and any `.ghz`, reported as not read by `ghx-scripts`) first and then the `.gh` files, each in path order. A file named on the command line is read whatever its extension; its first bytes decide the format.

Example: the MIT-licensed workshop file [`00_install.ghx`](https://github.com/gramaziokohler/workshop_compas_fab_2/blob/aa1e06466d667ff8f30e3d7e14acb04023ab0281/examples/00_install.ghx) (not included in this repository) has one Rhino 8 Python 3 Script that asks Rhino to install `compas_fab` into an environment named `workshop_fab2`:

```console
$ ghx-scripts 00_install.ghx
00_install.ghx (ghx): 1 code component(s), 1 package reference(s), 0 timer(s), 0 Hops, 0 expression(s), 0 cluster(s) opened
  CODE  python3-r8 "Python 3 Script" shown as "Check installation"  13 lines, 221 bytes, sha256 f5ba265fe16c5f8b
        line 1: pip compas_fab>=2 [unpinned]
        line 2: venv workshop_fab2
This lists code and package references; it does not say whether they are harmful. Locked/Hidden state is shown only when saved in the file.
$ ghx-scripts 00_install.ghx --fail-on packages > /dev/null; echo $?
1
```

`# env:` and `# venv:` lines name an environment, not a package: they are listed but not counted as package references. A component inside a cluster gets `in cluster Outer > Inner` after its name. Its saved state follows in brackets, for example `[locked (disabled)]` or `[locked (disabled), preview off]`; nothing is shown when the file saved neither item.

`--show-code` adds the source to the text report (each line starts with `| `) and to JSON (key `source`). The Markdown report never contains source code. Names and code are printed with control characters, terminal escape sequences and bidirectional-text overrides replaced by `?`.

`--extract DIR` writes each embedded source to `DIR` (created if needed) under a generated name, never a name taken from the file: the file's number and the component's number in report order (counting only files that were read), the component kind, the first 8 hex digits of its instance GUID, and `.py`, `.cs` or `.txt`, for example `001-0001-python3-r8-b4631747.py`. Files are created without the executable bit and hold the source exactly as saved: they are **not** cleaned of control characters, so open them in an editor that shows them. Linked (not embedded) sources are not written. An existing file is never overwritten: the first name that already exists stops the extraction with exit 2 (`could not extract (File exists); nothing is overwritten.`), and files written before it stay. Use a new, empty directory for each run. The report is printed first, and extraction also runs when a file could not be read or a `--fail-on` condition is hit; standard error says how many files were written.

| Exit code | Meaning |
|---|---|
| 0 | Every file read; no `--fail-on` condition hit (or none given) |
| 1 | Every file read; at least one file hits a `--fail-on` condition |
| 2 | A file, or a cluster in it, could not be read (including a missing path, a folder with no `.ghx` or `.gh`, and Grasshopper 2 `.ghz`); bad arguments; or `--extract` could not write. This wins over 1: a definition is never reported as having no scripts when part of it was not read |

`--fail-on` is repeatable; each condition is checked per file, and one file that hits one condition is enough for exit 1:

| `--fail-on` | Hit when a file has |
|---|---|
| `code` | a script component of any kind, including `unknown-code`, linked and locked (disabled) ones |
| `packages` | a package reference: pip, NuGet, Yak, wheel, assembly, or `unrecognised` (`# env:` / `# venv:` lines do not count) |
| `git` | a pip reference with a `git+` URL (flag `git_url`) |
| `custom-index` | a pip reference whose `--index-url` / `-i`, `--extra-index-url` or `--find-links` / `-f` is a URL (flag `custom_index`) |
| `local-path` | a reference to a local path: an index or find-links path, `--editable`, a package, wheel or assembly given as a path (flag `local_path`) |
| `timer` | a Trigger component |
| `hops` | a Hops component |
| `any` | `code`, `packages`, `timer` or `hops`. Expression components are listed but no condition checks them |

**JSON (`ghx-scripts/1`).** The document has `schema` (`"ghx-scripts/1"`), `files` (one entry per file read) and `errors` (`file` and `error` for each file not read). Each file entry has:

- `file`, `source_format` (`"ghx"` or `"gh"`), `warnings`;
- `code_components`, one per script component: `kind` (`python3-r8`, `ironpython2-r8`, `csharp-r8`, `ghpython`, `csharp-legacy` or `unknown-code`), `type_guid`, `name`, `nickname`, `instance_guid`, `cluster_path` (the names of the enclosing clusters from the top level down; empty at the top level), `embedded`, `lines`, `bytes`, `sha256` (of the source as UTF-8; `0`, `0` and `null` for a linked source), `directives`, `locked`, `hidden`; and only when they apply `linked_path`, `heuristic: true` (an `unknown-code` entry found by item shape), `decode_errors` (characters that were not valid UTF-8 and were replaced) and `source` (with `--show-code`);
- each directive has `provider` (`pip`, `nuget`, `yak`, `wheel`, `assembly`, `env`, `venv` or `unrecognised`), `spec`, `line` (1-based) and `flags` (any of `git_url`, `custom_index`, `local_path`, `editable`, `no_index`, `unpinned`, `pep723`, `unterminated_block`, `line_too_long`);
- `triggers` (`name`, `nickname`, `instance_guid`, `cluster_path`, `interval_ms`, which is null when the saved value is not a whole number written with 1 to 10 digits 0–9, and `targets`), `hops` (the same first four, plus `location`, `location_kind` `"url"`, `"path"` or `"none"`, and `synchronous`) and `expressions` (the same first four, plus `expression`, cut at 500 characters);
- `clusters`: `count` (cluster definitions opened), `max_depth`, and `not_inspected`, which is always 0 because a cluster that cannot be opened makes the whole file not read;
- `enabled_state`: always `"per component"` (see `locked` / `hidden`);
- `summary`: the counts `--fail-on` checks: `code`, `packages`, `git`, `custom_index`, `local_path`, `timer`, `hops`, plus `expressions`.

The Markdown report has one table per file (Kind, Name as name / nickname, Cluster, Lines, State, Package references) and a line with the timer, Hops, expression and cluster counts. Its State column says `not saved` where JSON says `"not read"`.

**Limits.** At most 4 MiB of source per component and 64 MiB per file, checked before the base64 text is decoded; over that, the file is not read (exit 2). The `.gh` and cluster limits above also apply. From Python, `ghxdeps.scripts.read_scripts(path, limits=ScriptLimits(...))` changes the source limits.

**Supported.** Python 3.10 or newer; tested on Python 3.10 to 3.14 on Linux, not on Windows or macOS. Grasshopper 1 `.ghx` and `.gh`, clusters included. Component types: the Rhino 8 Script components (Python 3, IronPython 2 and C#, whose source is stored as base64), GhPython Script and the legacy C# Script, recognised by type GUIDs taken from openly published files. Not checked: files saved by Rhino 9, the Rhino 8 Script component's linked-file mode, and password-protected clusters.

**Not checked in Rhino.** Everything above comes from reading saved files; Rhino and Grasshopper were not run. The meaning of `Locked` and `Hidden` is taken from how public files save them, not confirmed by toggling them in Grasshopper. Reference keywords are matched in lower case only, so `#R:` and `#Requirements:` lines are not listed; whether Rhino reads them is not known. A short-form line with pip options (`#requirements: --index-url https://… numpy`) is listed as one `unrecognised` reference, which counts for `--fail-on packages` but not for `custom-index`.

**What this does not tell you.** It is an inventory, not a verdict. It does not say whether code is harmful, and a file with no listed scripts can still do things when opened (plug-in components run their own code). A disabled component is shown as `locked (disabled)` only when its `Locked` item is saved; a disabled cluster or group is not followed down to the scripts inside it. Scripts in Grasshopper 2 `.ghz` files, VB Script components and data input/output components are not listed yet. Package references are read as text; whether Rhino would accept a given line is decided by Rhino.

## Grasshopper 2 `.ghz` files (plug-in requirements)

Grasshopper 2 (Rhino 9) saves `.ghz` files, which are zip archives. When it saves, it records the plug-ins the document relied on in an entry named `Requirements.root`. `ghx-deps` and `ghx-deps-diff` read that entry, without Rhino, and report each plug-in with its name, the version it was saved with, whether it ships with Grasshopper ("core") and how many object types it contributed. Only `Requirements.root` and the small `version` entry (at most 4 KiB; its first byte is reported as `archive_version`) are decompressed, in memory; when `Requirements.root` is missing, `Plugins.txt` is read instead for the error report. The document itself (`Document.root`) is not, so components, scripts, clusters and file paths are not listed for `.ghz` files.

Example (a public Rhino 9 forum attachment, renamed; the file is not included in this repository):

```
## tower.ghz (Grasshopper 2 .ghz, Requirements.root)

3 plug-in requirement(s) recorded: 0 third-party, 3 shipped with Grasshopper. Only the requirements entry is read; Document.root is not read, so components, scripts, clusters and file paths are not listed.

No third-party plug-ins recorded.

Shipped with Grasshopper (never reported as missing):

| Plug-in | Version | Core | Object types | GH2 id (GUID) |
|---|---|---|---|---|
| Annotations | 9.2.26328.7001 | yes | 1 | 00000000-45ef-422a-b54d-73b4c79a71c4 |
| Grasshopper | 9.2.26328.7001 | yes | 4 | 00000000-390c-4df5-8778-eca7227dc7cb |
| Metamathics | 9.2.26328.7001 | yes | 4 | 00000000-f687-4cd3-8df8-747ec632c4ca |
```

- **Third-party plug-ins are tested on synthetic files only.** Every public `.ghz` we have read so far records only plug-ins shipped with Grasshopper: 48 files, 35 with `Requirements.root` (core plug-in versions 9.0.26239 to 9.3.26327) and 13 older ones with only a `Plugins.txt`, all of whose rows are marked `STANDARD`. Rows for third-party plug-ins follow the same layout in our synthetic test files, but no real `.ghz` that uses a third-party plug-in has been checked yet. If you have one that ghx-deps cannot read, please open an issue.
- **Core plug-ins** are listed under "Shipped with Grasshopper" and are never reported as missing, not allowed, not found or without a build.
- **Allowlist:** third-party `.ghz` plug-ins are matched by name only. A GH1 Id, a raw `gh2_id` or a `gh2_guid` in the list does not match them, so `--allow 00000000-01f4-0000-0000-000000000000` still reports that plug-in as not allowed (exit 1); list it by its display name.
- **`--yak`** looks up third-party `.ghz` plug-ins by their display name (one request each; none for core plug-ins). Grasshopper 2 says the display name is not a Yak package name, although they are often similar, so the readiness record says `"yak_match": "name"`.
- **`--installed`** is not applied to `.ghz` plug-ins: their `installed` is `null` with an `installed_note`, and `--fail-on missing` does not fail on them.
- **Ids:** Markdown shows each GH2 id as a GUID (`gh2_guid` in JSON), reading the 16 stored bytes in .NET byte order (`Guid.ToByteArray`: the first three groups little-endian, the last two as stored). For example, the stored bytes `000000000c39f54d8778eca7227dc7cb` (JSON `gh2_id`) are the GUID `00000000-390c-4df5-8778-eca7227dc7cb` (Grasshopper): `00000000` stays, `0c39` becomes `390c`, `f54d` becomes `4df5`, and `8778` and `eca7227dc7cb` are unchanged. In every public sample we checked, that GUID is the id the same plug-in has in Grasshopper 2's `Plugins.txt`; plug-ins shipped with Grasshopper start with `00000000-`. Those samples are all core plug-ins, so the byte order of a third-party id (whose first group is not `00000000`) follows the .NET convention but has been checked on synthetic ids only. JSON also keeps the raw 32 hex digits as `gh2_id`, which stays the key for de-duplication and `ghx-deps-diff`. `.ghz` plug-ins never pair with `.ghx`/`.gh` libraries. `ghx-deps-diff a.ghz b.ghz` compares plug-ins by GH2 id and reports added, removed and changed versions (`plugin ...: 1.2.3.4 -> 1.3.0.0`, `absent -> ...`); comparing a `.ghz` with a `.ghx`/`.gh` works but says once that their plug-ins are never paired.
- **JSON:** `.ghz` file entries add `format: "ghz"`, `ghz` (`archive_version`, `requirements_entry`, `requirements_count`, `document_parsed: false`) and `container` (the zip facts, `requirements_parsed: true`); their libraries add `gh2_id`, `gh2_guid`, `core`, `object_types` (null when the file lists none) and, when present, `unknown_fields`. A report that contains a `.ghz` has `"schema_version": "1.2"`. Reports without `.ghz` files are unchanged. A `.ghz` entry's `source_format` is `"ghz"`. Because the document is not read, its Grasshopper 1 keys are `null` (`grasshopper_version`, `archive_version`) or empty (`object_count` 0, `components`, `script_components`, `clusters` 0, `file_references`, and `cluster_scan` with `enabled: false`): for a `.ghz` that means "not read", not "none". Readiness records for `.ghz` plug-ins are described under [Rhino 9 readiness](#rhino-9-readiness-and-pre-open-check-optional).
- **Not read (exit 2):** a `.ghz` with no `Requirements.root` at the top of the archive (saved before Grasshopper 2 recorded requirements, or not a Grasshopper 2 file); if it has a `Plugins.txt`, its first 50 lines appear in the JSON error entry (`ghz.plugins_txt`), and the lines in the form `<id> (<version>) "<name>"` as `ghz.plugins_txt_entries` (`id`, `guid`, `standard`, `version`, `name`; an id starting `STANDARD-`, seen for plug-ins shipped with Grasshopper, is read as `00000000-` with `standard: true`). The error message names up to 10 of them, third-party first. Repeated rows (same GUID, version and name; `STANDARD-` and `00000000-` count as the same id) are named and counted once in the message, for example "lists 1 plug-in(s) (3 rows, 2 of them repeat an earlier row)"; JSON keeps every row in file order and adds `plugins_txt_duplicate_rows`. At most 10,000 rows are kept: JSON adds `plugins_txt_entries_total` (all matching rows) and `plugins_txt_entries_truncated`, and when the cap is hit the message says "at least 10000 plug-in(s)" and "Only the first 10000 of its N matching rows were read", and a `ghx-deps: warning:` line goes to stderr. If the `Plugins.txt` itself can't be read (over 1 MiB, encrypted, compressed more than 1,000:1), the message says so ("It has a Plugins.txt entry, but it was not read: …") and the JSON error entry has `ghz.plugins_txt_error` with `plugins_txt` and `plugins_txt_entries` set to `null`. In every case the file stays not read (exit 2). `Plugins.txt` is undocumented, so this list is for information only: it is not checked as requirements and the file stays not read. Also not read: an entry that is encrypted, over 1 MiB, compressed more than 1,000:1, or whose contents don't match the layout exactly (unknown value types, more than 64 values or child nodes per node, 10,000 plug-ins, 100,000 ids, strings over 4,096 bytes, nesting over 8 levels, truncated data, trailing bytes, or a plug-in count that doesn't match). The message names the byte offset. A partial list is never reported.
- The format was worked out from public sample files and Grasshopper 2's public SDK documentation; no Grasshopper or Rhino code was used. A later Grasshopper 2 build may change it; ghx-deps then reports the file as not read rather than guessing.
- **Not checked in Rhino 9.** ghx-deps was not run next to Rhino 9 or Grasshopper 2. Whether Grasshopper 2 opens a file without asking for the plug-ins listed here was not tested, whether the GUIDs shown match what Grasshopper 2 or the Package Manager shows for a plug-in was not checked inside Rhino, and files saved by Rhino 9 builds outside the range above have not been read. The tests use synthetic archives written by `tests/ghz_writer.py`.

## What it reads, and what it can't see

- **Libraries** come from the definition's own `GHALibraries` list, which Grasshopper writes when it saves. If an older Grasshopper didn't record a library, `ghx-deps` can't report it.
- **Components** are counted by their stored name and type GUID at the top level of the canvas. Components inside **clusters** are reported separately; see [Clusters](#clusters).
- **Script components** (C#, VB, Python) are flagged by name in the `ghx-deps` report, and libraries their code imports are not detected. `ghx-scripts` finds script components by type instead, renamed ones included, and lists the packages their code asks Rhino to install; see [List scripts and package references before opening](#list-scripts-and-package-references-before-opening-ghx-scripts).
- **File paths:** text values that look like absolute paths ending in a known file extension are listed. This is a heuristic, so it can miss paths or list ones that aren't really used.
- **Binary `.gh` files** are read with a best-effort reader; see the next section.
- **Text from the file is untrusted.** In Markdown and text output, names, versions, paths and messages from the definition have control characters, terminal escape sequences and bidirectional-text overrides replaced by `?`, and table cells escape `|`, `\` and the backtick. This includes the text output of `ghx-groups` and `ghx-sliders`. U+061C (Arabic letter mark) and U+2028 / U+2029 (line and paragraph separators) are replaced too. A file name that is not valid UTF-8 (possible on Linux) is shown with `?` for the bytes that can't be decoded; JSON keeps them as `\udcXX` escapes. JSON keeps the exact values, so escape them yourself before putting them into HTML, Markdown or a terminal.
- XML is parsed with Python's `xml.etree.ElementTree`, which does not fetch external entities. Still, only run it on files you would open in Grasshopper anyway.
- Each `.ghx` is read into memory whole. Peak memory is roughly ten times the file size (about 0.7–0.8 GB for a 77 MB definition in our tests). There is no size limit for `.ghx`. A `.gh` is also read whole, within the limits below.

Tested on synthetic `.ghx` fixtures (generated by `scripts/make_fixtures.py`), binary `.gh` versions of them (written at test time by `tests/ghbin_writer.py`) and synthetic Grasshopper 2 `.ghz` archives (written at test time by `tests/ghz_writer.py`) on Linux, Python 3.10–3.14. `--yak` is tested with invented server answers and never uses the network in the default test run; the live Yak test is opt-in (`GHXDEPS_LIVE_YAK=1 python -m pytest ghx-deps/tests -m network`). Also spot-checked by hand on two openly published `.ghx` files, which are not included in this repository.

## Binary `.gh` files (best-effort)

Grasshopper saves `.gh` by default. Its binary format is not documented, so ghx-deps reads it with a small reader of its own (`ghxdeps/ghio_binary.py`), written from the public list of Grasshopper value type codes and from inspecting openly published files. GH_IO is not used. The reader turns a `.gh` into the same structure as a `.ghx`, and the same code then lists libraries, components and file paths, so both formats give the same answers.

- **All or nothing.** A `.gh` is read completely or not at all. If it is damaged, truncated, uses a value type the reader does not know, or goes over a limit, it is reported as not read with the reason (exit 2), never as a partial result. In that case, open it in Grasshopper, use File > Save As, choose `.ghx`, and run again.
- **Format by content.** The first bytes decide, not the file name: a `.ghx` that is really binary is read as `.gh`, and a `.gh` that is really XML is read as `.ghx`, each with a warning.
- **Reports.** In Markdown, the file heading says "(binary .gh, best-effort reader)" and warnings are listed under it. In JSON, every file entry has `source_format` (`"ghx"` or `"gh"`; `"ghz"` for Grasshopper 2 files) and `warnings` (a list, usually empty); `.gh` entries also have `"reader": {"name": "ghio-binary", "version": 1, "best_effort": true}`. Existing keys are unchanged.
- **Text in a `.gh`** is made to fit what a `.ghx` can hold when it is read: bytes that are not valid UTF-8 become U+FFFD, carriage returns become line feeds, and control characters other than tab and line feed become `?`. This applies to every output, JSON included, and the file's `warnings` say so ("Some text contained control characters; they were replaced with '?'.").
- **Limits** (hostile files): 256 MiB on disk, 256 MiB after decompression (checked while decompressing), 64 levels of nesting, 1,000,000 items or sub-chunks per chunk and 1,000,000 in total (all clusters together; about 0.3–0.5 GB of memory per million in our measurements, depending on the Python version and the kind of item). Lengths and counts are checked against the bytes that are left. The limits can be changed from Python (`ghxdeps.ghio_binary.Limits`), not from the command line.
- **Not interpreted:** byte arrays, bitmaps and internalised geometry (only their length is kept). The one exception is a cluster's stored definition, see [Clusters](#clusters).
- **Which commands:** `ghx-deps`, `ghx-deps-diff` and `ghx-scripts` read `.gh`. `ghx-groups`, `ghx-notes`, `ghx-wires` and `ghx-sliders` still read `.ghx` only and exit 2 on `.gh`.
- **Checked against:** two openly published definitions that are available as both `.gh` and `.ghx` give the same libraries, components and file paths from either file; eleven public `.gh` files (Grasshopper 0.9.76 to 1.0.8) are read completely. These files are not included. To run the same check on your own files, put `.gh` files (with a `.ghx` of the same name, if you have one) in a folder and run `GHXDEPS_GH_SAMPLES=folder python -m pytest ghx-deps/tests -k real_samples`.
- **Not checked:** `.gh` files saved by Rhino 9, and nine value types that did not occur in any sample.

## Clusters

A cluster stores its inner definition as a byte array (`ClusterDocument`): in a `.gh` the same raw-deflate archive as the file, in a `.ghx` that archive as base64 text. `ghx-deps` and `ghx-deps-diff` open these with the same reader and the same limits, including clusters inside clusters, and add what they find:

- **Libraries.** Some files record a plug-in library inside a cluster that the top-level `GHALibraries` does not list. Those are merged into the library list (so `--allowlist`, `--installed`, `--yak`, `--fail-on` and `ghx-deps-diff` see them) and marked `"cluster_only": true` in JSON (the key appears only when true) and "(only inside clusters)" in Markdown. Some saves record no library list inside clusters at all; then the components below are all the report can show, and a plug-in used only inside such a cluster can still be missing.
- **Components, scripts and paths.** Each file entry in JSON has a new `cluster_scan` object: `enabled`, `documents` (cluster archives opened), `max_depth`, `object_count`, `components` (name, GUID, count), `cluster_only_components`, `script_components`, `libraries`, `cluster_only_libraries` and `cluster_only_file_references`. Absolute file paths found inside clusters are also merged into `file_references`. The top-level `object_count`, `components`, `script_components` and `clusters` keep their meaning (top level only). `clusters` still counts objects named "Cluster"; a renamed cluster is counted in `cluster_scan.documents` but not there. `ghx-deps-diff` reports changes in cluster components as kind `cluster_component`.
- **All or nothing, again.** If a cluster cannot be opened (damaged, over a limit, nested more than 16 levels, more than 10,000 clusters in a file, the whole file over the size and item totals, which all clusters share, a `ClusterDocument` item with a type code other than 20 (byte array) in a `.gh` or `.ghx`, or, in a `.ghx`, one with no `<stream>` data), the file is reported as not read with the cluster's position and the reason, and the exit code is 2. A definition that was only partly checked must not pass a gate. `ghx-deps --no-clusters` reads the top level only, as before, and says in the report that cluster contents were not read.
- **Not checked:** which plug-in a component belongs to when no library is recorded (the file stores only a component's name and GUID); `.ghx` cluster streams were checked on three openly published files and `.gh` clusters on three, not on files saved by Rhino 9.

## Known issues

- **Third-party Grasshopper 2 plug-ins have been checked on synthetic `.ghz` files only.** Every public `.ghz` read so far records only plug-ins shipped with Grasshopper, so the third-party rows (and the byte order of a third-party GUID) have not been confirmed on a real file. See [Grasshopper 2 `.ghz` files](#grasshopper-2-ghz-files-plug-in-requirements).
- **Not run on Windows, macOS or next to Rhino.** 0.3.0 was tested on Linux only. Grasshopper and Rhino were not run, so nothing here confirms how Rhino 8 or Rhino 9 opens a file.
- **Allowlist and `.ghz`:** third-party `.ghz` plug-ins are matched by display name only; a GUID in the list does not match them.
- **`Plugins.txt` saved as UTF-16** (in a `.ghz` without `Requirements.root`) is not split into rows: the message says no line has the expected form. The file is reported as not read (exit 2) either way, so only the information in the error report is affected.
- **List files in UTF-16 without a byte-order mark** are not detected. They are read as UTF-8, so no entry matches: every library is reported as not allowed (or not installed), and the command exits 1 with no hint about the encoding. It fails closed, never passes by mistake. Save list files as UTF-8, or as UTF-16 with a byte-order mark (what Windows PowerShell 5.1 writes).
- A file named `.ghx` that starts like a zip archive but is too damaged to read is described as "named .ghz". It is still reported as not read (exit 2).
- **`--no-clusters` and renamed clusters.** The note "Cluster contents were not read (--no-clusters)" is only printed when the file has an object named "Cluster". If every cluster was renamed on the canvas, the top-level-only report says nothing about clusters. In JSON, `cluster_scan.enabled` is `false` either way, so treat any `--no-clusters` report as top level only.
- **Plug-in versions inside clusters.** A library is listed once per plug-in. When a cluster records a different version of a plug-in that is already listed (at the top level or in an earlier cluster), the first version is kept and the other one appears nowhere in the report. For the same reason `ghx-deps-diff` can't see a version change that happens only inside a cluster.
- **Same plug-in under another name inside a cluster.** If a cluster records a plug-in with the same Id as a top-level library but a different display name, it is listed a second time, marked as used only inside clusters. This fails closed: with `--installed` or an allowlist that names only one of the two, the second entry is reported as missing or not allowed. Adding the plug-in's Id to the list matches both.

**Fixed in 0.2.0:** an allowlist that starts with a UTF-8 byte-order mark no longer loses its first entry. In 0.1.0, the first name in such a file never matched, so it was reported as not allowed (exit 1). Windows PowerShell 5.1 (`Out-File -Encoding utf8`) and older Notepad versions write the mark. If you still use 0.1.0, put a `#` comment on the first line or save the file as UTF-8 without BOM.

## Report issues

Open an issue at https://github.com/limenlabsdev/LIMENLABSPUBLIC/issues with the command you ran, the output of `ghx-deps --version`, your operating system and Python version, and the output (`--format json` output is the most useful). For a `--yak` problem, say whether you used `--yak-cache`, `--yak-offline` or `--yak-source`. For a `.gh` that is reported as not read, include the reason line from the report, and say whether the same definition saved as `.ghx` (File > Save As) reads. For `ghx-scripts`, include the `--format json` report (leave out `--show-code` unless you may share the code), the Rhino version that saved the file, and which component or reference was missed or misread. For a Grasshopper 2 `.ghz`, include the `--format json` report (or the "Not read" reason) and the Rhino 9 build that saved the file, and say whether the definition uses third-party plug-ins: a `.ghz` with a third-party plug-in is useful even when it reads correctly, because none has been checked yet. Attach a file only if you are allowed to share it. If `--extract` writes outside its directory or follows a link, report it privately as described in [SECURITY.md](../SECURITY.md).

## License

MIT (see LICENSE). No third-party code is included.
