# Security policy

## Supported versions

Only the latest release of each tool gets fixes.

| Tool | Supported |
|---|---|
| inspect3dm | 0.2.x |
| 3dm-diff | 0.1.x |
| ghx-deps | 0.2.x |

## What the tools do with your files

All the commands in this repository only read the files you give them. They do not write to, repair, or upload them, and collect no telemetry. They make no network calls, with one opt-in exception: `ghx-deps --yak` sends each recorded plug-in's Id and name (nothing else from your files) to the Yak package server, `https://yak.rhino3d.com` unless you pass `--yak-source` (which also accepts a plain `http://` URL, for a local mirror; answers over plain HTTP are not protected in transit). No account or token is used. `--yak` is the only option in this repository that uses the network; without it, every command works offline. With `--yak-cache`, the answers are written to the directory you name.

`ghx-deps` parses `.ghx` XML with Python's standard-library parser (expat); in our tests it did not fetch external entities and rejected entity-expansion ("billion laughs") input. Binary `.gh` files are not parsed. For Grasshopper 2 `.ghz` files (zip archives) it reads only the zip's central directory, one record at a time and at most 100000 entries; nothing is extracted or decompressed. Yak answers larger than 8 MiB are refused, and redirects to another host or from https to http are not followed.

## Reporting a vulnerability

Please do not open a public issue for a security problem. Report it privately through GitHub: on the repository's **Security** tab, choose **Report a vulnerability**. Include the tool and version (`--version`), the command you ran, and what happened. Do not attach client or confidential models; a small file you made yourself that shows the problem is enough.

You should get a first reply within 7 days. This is a small project maintained alongside other work, so fixes may take longer; we will tell you what we plan to do and credit you in the changelog if you want.

Problems in `rhino3dm` or openNURBS themselves belong to McNeel; we will tell you if a report should go to them.
