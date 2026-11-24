# Changelog

## 0.2.0 (unreleased)

- `--yak`: report which plug-ins a definition records publish a build for a target Rhino major (default 9) on the Yak package server. Matching is by plug-in Id, then exact name; nothing is guessed. Statuses describe published builds, not tested compatibility. Network use is opt-in; responses can be cached (`--yak-cache`) and replayed offline (`--yak-offline`).
- `--installed FILE`: offline pre-open check of a definition's plug-ins against a list of installed ones.
- `--fail-on not-allowed|missing|not-found|no-rhN-build`. Existing exit codes are unchanged. A lookup failure that affects a requested condition exits 2.
- JSON: `schema_version` "1.1" and a `readiness` object, only when the new options are used.
- Grasshopper 2 `.ghz` files: folder scans used to skip them silently; they are now listed as not read (exit 2) with a plain reason. The zip's entries are listed (nothing is extracted) and the report says whether `Requirements.root` is present and that it was not parsed. JSON error entries for them add a `container` object; other error entries are unchanged. A zip file named `.ghx` gets the same message instead of "not valid XML". The same reason appears in `ghx-deps-diff`, `ghx-groups`, `ghx-notes` and `ghx-wires`.
- `--yak`: a library with the null Id is never searched by Id; if its name is not a bundled one, the exact-name lookup still runs.

## 0.1.0 (2026-11-15)

- First public release: a dependency manifest for Grasshopper `.ghx` files listing recorded plug-in libraries, components, script components, clusters, and absolute file paths. It produces Markdown and JSON, and an allowlist can fail a CI build.
- Reads `.ghx` (XML) only; binary `.gh` is not supported. Tested on synthetic `.ghx` files on Linux only.
