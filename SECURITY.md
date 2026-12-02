# Security policy

## Supported versions

Only the latest release of each tool gets fixes.

| Tool | Supported |
|---|---|
| inspect3dm | 0.2.x |
| 3dm-diff | 0.1.x |
| ghx-deps | 0.2.x |

## What the tools do with your files

All the commands in this repository only read the files you give them. They do not write to, repair, or upload them, and collect no telemetry. Besides `--yak-cache` (below), the only option that writes files is `ghx-scripts --extract DIR`: it copies the embedded script sources into `DIR` as new files with generated names, never overwrites a file, never sets the executable bit, and runs nothing. The commands make no network calls, with one opt-in exception: `ghx-deps --yak` sends each recorded plug-in's Id and name (nothing else from your files) to the Yak package server, `https://yak.rhino3d.com` unless you pass `--yak-source` (which also accepts a plain `http://` URL, for a local mirror; answers over plain HTTP are not protected in transit). No account or token is used. `--yak` is the only option in this repository that uses the network; without it, every command works offline. With `--yak-cache`, the answers are written to the directory you name.

`ghx-deps` parses `.ghx` XML with Python's standard-library parser (expat); in our tests it did not fetch external entities and rejected entity-expansion ("billion laughs") input. Binary `.gh` files, and the cluster definitions stored inside `.gh` and `.ghx` files, are read with the package's own reader within fixed limits (size, nesting depth, item counts; listed in the ghx-deps README); a file that goes over a limit is reported as not read. `ghx-scripts` decodes at most 4 MiB of script source per component and 64 MiB per file. For Grasshopper 2 `.ghz` files (zip archives), `ghx-deps` and `ghx-deps-diff` read the zip's central directory one record at a time (at most 100000 entries) and then decompress, in memory only, the `Requirements.root` entry (at most 1 MiB) and the small `version` entry (at most 4 KiB), or `Plugins.txt` (at most 1 MiB) when `Requirements.root` is missing. Nothing is written to disk and no other entry is decompressed. An entry that is encrypted, compressed more than 1,000:1, stored with a method other than stored or deflate, or larger than its limit (also checked while decompressing), and requirements data that do not match the expected layout and its fixed limits, make the file "not read" (exit 2); a partial list is never reported. The other commands only list a `.ghz`'s entries and report it as not read. Yak answers larger than 8 MiB are refused, and redirects to another host or from https to http are not followed.

Text from a definition is treated as untrusted. In the Markdown and text output of `ghx-deps`, `ghx-deps-diff` and `ghx-scripts`, control characters, terminal escape sequences and bidirectional-text overrides are replaced by `?`, and Markdown table cells escape `|`, `\` and the backtick. `ghx-groups` and `ghx-sliders` text output does not do this yet (their `--json` output is escaped), and files written by `ghx-scripts --extract` hold the source as saved. JSON keeps the exact values, and `ghx-deps` JSON does not escape non-ASCII characters, so escape values yourself before showing them in a terminal, HTML or Markdown.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. Include the tool and version (`--version`), the command you ran, and what happened. Do not attach client or confidential models; a small file you made yourself that shows the problem is enough.

You should get a first reply within 7 days. This is a small project maintained alongside other work, so fixes may take longer; we will tell you what we plan to do and credit you in the changelog if you want.

Problems in `rhino3dm` or openNURBS themselves belong to McNeel; we will tell you if a report should go to them.
