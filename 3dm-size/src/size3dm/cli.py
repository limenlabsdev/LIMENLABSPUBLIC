"""Command line: 3dm-size FILE [--top N] [--format text|markdown|json]."""
from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .archive import SizeError, scan
from .report import clean, render_markdown, render_text

DESCRIPTION = """\
Report where the bytes of a Rhino .3dm file are stored. Does not open Rhino.

It reads the file's chunk structure only (no rhino3dm, no geometry decoding,
no network): sizes per table, per object type and per object, and the plug-in
data stored in the user table. It reports where bytes are, not why.

Exit codes: 0 scanned, 1 scanned but the file structure had problems,
2 the file could not be scanned."""


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="3dm-size", description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("file", help="a .3dm file written by Rhino 5 or newer (archive version 50 or later)")
    p.add_argument("--top", type=int, default=10, metavar="N",
                   help="list the N largest objects (default 10, 0 for none)")
    p.add_argument("--format", choices=("text", "markdown", "json"), default="text",
                   help="output format (default text)")
    p.add_argument("--version", action="version", version=f"3dm-size {__version__}")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if args.top < 0:
        print("3dm-size: --top must be 0 or more", file=sys.stderr)
        return 2
    try:
        result = scan(args.file, top=args.top)
    except SizeError as e:
        print(f"3dm-size: {clean(e)}", file=sys.stderr)
        return 2
    data = result.to_dict()
    if args.format == "json":
        sys.stdout.write(json.dumps(data, indent=2, sort_keys=False) + "\n")
    elif args.format == "markdown":
        sys.stdout.write(render_markdown(data))
    else:
        sys.stdout.write(render_text(data))
    return 1 if data["errors"] else 0


def entry() -> None:
    sys.exit(main())
