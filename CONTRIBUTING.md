# Contributing

Thanks for trying the tools. The most useful contributions right now are reports from real use, because every test so far runs on synthetic files on Linux.

## Most wanted

- Results on **Windows or macOS**.
- **Files saved by Rhino 9** (or Rhino 7/8) that read differently from what Rhino shows. A small file you made yourself is best.
- Comparisons of `3dm-inspect` validity findings with Rhino's **Check** command, or of `--profile revit` findings with what **Revit** reports on import.
- Grasshopper `.gh` or `.ghx` definitions where `ghx-deps` misses or misnames a plug-in, or where `ghx-scripts` misses a script component or a package reference. Public files with VB Script or data input/output components are especially useful; `ghx-scripts` does not list those yet.
- Grasshopper 2 **`.ghz` files that use a third-party plug-in** (none has been checked yet), or a `.ghz` that `ghx-deps` reports as not read.

## Reporting a bug

Open an issue and pick a template. Include the command you ran, the output of the package's `--version` (`3dm-inspect`, `3dm-diff` or `ghx-deps`; the newer report commands such as `ghx-groups` and `3dm-layers` have none), and the output. **Attach a model only if you are allowed to share it.** Never attach client or employer files you do not own; describe the problem or make a small file that shows it instead. Security problems: see [SECURITY.md](SECURITY.md).

## Changing code

1. Open an issue first for anything bigger than a typo, so we can agree on the approach.
2. Each tool is its own Python package. Install it with its tests and run them from the repository root:

   ```text
   python -m pip install -e "./inspect3dm[test]"
   python -m pytest inspect3dm/tests
   ```

   (Same for `3dm-diff` and `ghx-deps`.) Python 3.10 or newer; the test suites are run on 3.10–3.13, and the `ghx-deps` suite also on 3.14. The tests never use the network; the one live Yak test in `ghx-deps` runs only with `GHXDEPS_LIVE_YAK=1`.
3. Tests build their own fixtures: `.3dm` files with `rhino3dm`, and synthetic `.ghx` XML for `ghx-deps` (`scripts/make_fixtures.py` in each tool; binary `.gh`, clusters and script components are built at test time by `ghx-deps/tests/ghbin_writer.py` and `ghx-deps/tests/cluster_builder.py`, and Grasshopper 2 `.ghz` archives by `ghx-deps/tests/ghz_writer.py`). Add a fixture for a new case there; do not commit third-party or client models or definitions.
4. Keep the tools read-only, offline by default, and dependency-light: network use only behind an explicit option (like `ghx-deps --yak`), and no new runtime dependency without discussion in an issue.
5. If you change report output, update the README in the same pull request (the inspect3dm tests check its sample output) and add a line to the tool's `CHANGELOG.md`.
6. Write report messages as plain sentences that say what happened and what to check next.

By contributing you agree that your contribution is licensed under the repository's MIT license.
