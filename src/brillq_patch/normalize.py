"""Line normalizers used by the matching cascade."""

from __future__ import annotations

import re

# Typographic characters that models often substitute for plain ASCII.
_PUNCTUATION = {
    "\u2018": "'",
    "\u2019": "'",
    "\u201a": "'",
    "\u201b": "'",
    "\u2032": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u201e": '"',
    "\u201f": '"',
    "\u2033": '"',
    "\u00ab": '"',
    "\u00bb": '"',
    "\u2010": "-",
    "\u2011": "-",
    "\u2012": "-",
    "\u2013": "-",
    "\u2014": "-",
    "\u2015": "-",
    "\u2212": "-",
    "\u2026": "...",
    "\u00a0": " ",
    "\u2002": " ",
    "\u2003": " ",
    "\u2007": " ",
    "\u2009": " ",
    "\u202f": " ",
    "\u3000": " ",
}
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_TABLE = str.maketrans({**_PUNCTUATION, **{chr(k): v for k, v in _ZERO_WIDTH.items()}})
_SPACES = re.compile(r"\s+")


def restore_plain(char: str) -> str | None:
    """The plain replacement of a typographic or invisible character, or None for ordinary ones."""
    if ord(char) in _ZERO_WIDTH:
        return ""
    return _PUNCTUATION.get(char)


def character_class(char: str) -> str:
    """The kind of a typographic character: quote, dash, space, ellipsis or invisible."""
    plain = restore_plain(char)
    return {"'": "quote", '"': "quote", "-": "dash", " ": "space", "...": "ellipsis", "": "invisible"}.get(plain or "", "other")


def exact(line: str) -> str:
    """The line itself; in a file with mixed line endings a line may still carry its ``\\r``."""
    return line.removesuffix("\r")


def rstrip(line: str) -> str:
    return line.rstrip()


def unicode(line: str) -> str:
    return line.translate(_TABLE).rstrip()


def indent(line: str) -> str:
    """Ignore indentation and collapse inner runs of whitespace."""
    return _SPACES.sub(" ", line.translate(_TABLE)).strip()


TIERS = (
    ("exact", exact),
    ("trailing_whitespace", rstrip),
    ("unicode", unicode),
    ("indentation", indent),
)


def leading_ws(line: str) -> str:
    return line[: len(line) - len(line.lstrip(" \t"))]
