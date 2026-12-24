"""Readers for grammars written in other languages.

A frontend is a function from a document and its filename to EDS text, the native ``.gram``
dialect. To add one, list it in :data:`FRONTENDS`: the command line offers whatever is there.
"""

from collections.abc import Callable

from .regex import parse_regex

FRONTENDS: dict[str, Callable[[str, str], str]] = {
    "eds": lambda source, filename: source,
}

__all__ = [
    "FRONTENDS",
    "convert_to_eds",
    "parse_regex",
]


def convert_to_eds(source: str, language: str, filename: str = "<grammar>") -> str:
    """Translate a grammar from one of the :data:`FRONTENDS` languages to EDS text."""
    if language not in FRONTENDS:
        raise ValueError(f"unknown grammar language {language!r}; use {', '.join(FRONTENDS)}")
    return FRONTENDS[language](source, filename)
