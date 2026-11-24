# Changelog

## 0.2.0 (unreleased)

- `--yak`: report which plug-ins a definition records publish a build for a target Rhino major (default 9) on the Yak package server. Matching is by plug-in Id, then exact name; nothing is guessed. Statuses describe published builds, not tested compatibility. Network use is opt-in; responses can be cached (`--yak-cache`) and replayed offline (`--yak-offline`).
- `--installed FILE`: offline pre-open check of a definition's plug-ins against a list of installed ones.
- `--fail-on not-allowed|missing|not-found|no-rhN-build`. Existing exit codes are unchanged. A lookup failure that affects a requested condition exits 2.
- JSON: `schema_version` "1.1" and a `readiness` object, only when the new options are used.

## 0.1.0 (2026-11-15)

- First public release: a dependency manifest for Grasshopper `.ghx` files listing recorded plug-in libraries, components, script components, clusters, and absolute file paths. It produces Markdown and JSON, and an allowlist can fail a CI build.
- Reads `.ghx` (XML) only; binary `.gh` is not supported. Tested on synthetic `.ghx` files on Linux only.
