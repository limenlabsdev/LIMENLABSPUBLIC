# LIMEN Labs Public

Open-source research and tools for computational design and architectural software.

## Tools

| Tool | What it does | Version |
|---|---|---|
| [`inspect3dm`](inspect3dm/) | Checks `.3dm` files against a rule profile (validity, units, tolerances, meshes, layers, Revit import limits); `3dm-handover` inventories a file for a Rhino-to-Revit handoff | v0.3.0 |
| [`3dm-diff`](3dm-diff/) | Compares two `.3dm` files by object and layer ID; Markdown/JSON report; `git diff` driver | v0.1.1 |
| [`ghx-deps`](ghx-deps/) | Lists the plug-ins, components and file paths a Grasshopper `.ghx` or `.gh` needs, and the plug-ins a Grasshopper 2 `.ghz` records; allowlist CI gate; optional Rhino 9 readiness lookup; `ghx-sliders` for saved slider values; `ghx-scripts` lists script components and the packages they ask Rhino to install | v0.3.0 |
| [`3dm-size`](3dm-size/) | Reports where the bytes of a `.3dm` file are stored: per table, object type, largest objects and plug-in record; no Rhino and no `rhino3dm` needed | v0.1.0 |

Version is the latest tagged release. Rhino 9 status: the automated test suite also passes against the `rhino3dm` 9.2.0b2 pre-release on Linux. That is the only Rhino 9 testing. Nothing has been verified in Rhino 9 or in any Rhino application, and no file saved by Rhino 9 itself has been checked. The dependency pin stays `rhino3dm>=8,<9`, so `pip` installs rhino3dm 8.x.

All four are alpha, run headless without Rhino, are tested on synthetic files on Linux, and install from a checkout (no PyPI or Food4Rhino listing). They work offline; the only network use is `ghx-deps --yak`, which you have to ask for.

## inspect3dm

[`inspect3dm`](inspect3dm/) is a headless, rule-based inspector for Rhino `.3dm` files. It reads a model or a folder, checks it against a rule profile, and writes a Markdown or JSON report. The Rhino application is not required.

This is **v0.2 / alpha**, not a finished product. New in v0.2: a `revit` profile that flags edges and curves shorter than Revit's short-curve tolerance (about 0.79 mm), geometry beyond Revit's 10-mile and 20-mile distance limits, missing units, and coarse tolerances, before the file goes to Revit. It reads the `.3dm` only and has been tested on synthetic files, not against Revit itself. See [CHANGELOG](inspect3dm/CHANGELOG.md).

- Tested on Linux only. Windows and macOS should install via `rhino3dm` wheels but are untested.
- Large (5–10 GB) files are untested.
- Validity results come from McNeel's openNURBS library (via rhino3dm) and may differ from Rhino's Check command.
- The tool reports problems; it does not repair models, and it is not a substitute for Check.

### Try it

```text
git clone https://github.com/limenlabsdev/LIMENLABSPUBLIC.git
cd LIMENLABSPUBLIC
python -m pip install ./inspect3dm
3dm-inspect inspect3dm/samples/sample.3dm
3dm-inspect your-model.3dm --profile revit
3dm-handover your-model.3dm
```

See the [inspect3dm README](inspect3dm/README.md) for options, exit codes, profiles, and known limits.

### Run the tests

```text
python -m pip install -e "./inspect3dm[test]"
python -m pytest inspect3dm/tests
```

## 3dm-diff

[`3dm-diff`](3dm-diff/) shows what changed between two revisions of a `.3dm` file: objects added, removed or changed (geometry, layer, name, user text), layer changes, and document settings. It can also make `git diff` readable for `.3dm` files. Tested on synthetic files only and not across Rhino versions; see its [README](3dm-diff/README.md).

```text
python -m pip install ./3dm-diff
3dm-diff old.3dm new.3dm
```

## ghx-deps

[`ghx-deps`](ghx-deps/) lists what Grasshopper definitions need: recorded plug-in libraries, components, script components, clusters, and absolute file paths, including those recorded only inside clusters. With an allowlist it can fail a CI build. It reads `.ghx`, and binary `.gh` with a best-effort reader (a `.gh` it cannot read completely is reported as not read); from Grasshopper 2 `.ghz` files (Rhino 9) it reads only the plug-in requirements the file records (third-party plug-ins are tested on synthetic files only). With `--yak` it looks up which plug-ins publish a Rhino 9 build on McNeel's Yak package server (opt-in network use; published builds, not tested compatibility). `--installed` is an offline check against a list of installed plug-ins. See its [README](ghx-deps/README.md).

```text
python -m pip install ./ghx-deps
ghx-deps definitions/ --allowlist office-plugins.txt
ghx-deps-diff previous.ghx current.ghx
ghx-groups design.ghx         # outline named canvas groups and their members
ghx-scripts design.gh         # script components and package references, before opening
ghx-deps definitions/ --yak --fail-on no-rh9-build   # uses the network
```

## 3dm-size

[`3dm-size`](3dm-size/) shows where the bytes of a `.3dm` file are stored: every table, the object table by type and by the largest objects, and the plug-in records in the user table (a file's embedded files are stored there). It reads the file's chunk structure only, so it needs neither Rhino nor `rhino3dm`, and it does not say why a file is large. Tested on synthetic files only (files written by `rhino3dm` 8.35.0 and 9.2.0b2, and hand-built files), on Linux only; no file written by Rhino itself has been tested. See its [README](3dm-size/README.md).

```text
python -m pip install ./3dm-size
3dm-size your-model.3dm
```

## Additional handoff tools

The [inspect3dm package](inspect3dm/) also installs `3dm-handover` (new in 0.3.0) to inventory a `.3dm` before a Revit handoff: units, extents, closed vs open solids and meshes, and published distance/tolerance flags. It reads the file only and does not run Rhino or Revit. The [3dm-diff package](3dm-diff/) includes `3dm-layers` for layer counts, `3dm-tags` for user text, `3dm-duplicates` for identical serialized geometry and `3dm-views` for named camera settings. The [ghx-deps package](ghx-deps/) includes `ghx-notes` for canvas annotations, `ghx-wires` for wire endpoints and `ghx-sliders` (new in 0.2.1) for saved Number Slider values. Each of those 3dm-diff and ghx-deps extras accepts one file and prints JSON, except `ghx-sliders` and `ghx-groups`, which print text unless you add `--json`. `ghx-deps-diff` compares two revisions (`.ghx` or `.gh`, or the plug-in requirements of two `.ghz`). `ghx-scripts` lists the script components of a `.ghx` or `.gh`, clusters included, and the packages their code asks Rhino to install, as text, JSON or Markdown; `--extract` writes the sources to a folder for review. `3dm-handover` understands `--version`; the `3dm-diff` extras and the other `ghx-*` commands do not — use `3dm-diff --version` or `ghx-deps --version` when you report a problem with those.

## Rhino and Revit add-ins

The [handover add-ins](handover-addins/) bring `3dm-handover` into Rhino 8 and Revit 2025/2026 on Windows. Export a report from the saved `.3dm` in Rhino and review its findings in Revit before import. The add-ins currently build from source.

## License

MIT. See [LICENSE](LICENSE). Copyright (c) 2026 Sydney DeVille.

## Feedback

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to report a bug or propose a change, and [SECURITY.md](SECURITY.md) for security problems (please don't open a public issue for those).

This is an early release. Please [open an issue](https://github.com/limenlabsdev/LIMENLABSPUBLIC/issues) if you try any of the tools — especially if you can test on Windows or macOS, compare results with Rhino's Check command, or compare `--profile revit` findings with what Revit reports on import.
