"""Text from definition files made safe for terminals and Markdown.

Everything a definition stores (names, versions, authors, ids, paths, script source) is untrusted. Text
output and Markdown pass it through these helpers; JSON output keeps the exact values, because JSON
escaping already keeps them from steering a terminal or a document.
"""

from __future__ import annotations

import re

_ANSI = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)?|[@-Z\\-_])")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_CONTROL_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_TICKS = re.compile(r"`+")


def sanitize(text: object, *, multiline: bool = False) -> str:
    """``text`` with ANSI escapes, control characters and bidi overrides replaced by ``?``.

    ``multiline`` keeps newlines and tabs (for source text); otherwise they are replaced too.
    ``None`` and empty values give ``""``; other non-strings are converted with ``str``.
    """
    if text is None or text == "":
        return ""
    text = _ANSI.sub("?", str(text))
    return (_CONTROL if multiline else _CONTROL_LINE).sub("?", text)


def md_cell(text: object) -> str:
    """Sanitised text for one Markdown table cell: backslash, pipe and backtick escaped."""
    return sanitize(text).replace("\\", "\\\\").replace("|", "\\|").replace("`", "\\`")


def md_code(text: object) -> str:
    """Sanitised text as one Markdown code span; the fence is longer than any backtick run inside."""
    text = sanitize(text)
    longest = max((len(m.group()) for m in _TICKS.finditer(text)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"
