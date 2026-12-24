"""Readers for grammars written in other languages.

A frontend is a function from a document and its filename to EDS text, the native ``.gram``
dialect. To add one:

1. describe the language in a ``.lark`` file,
2. write a Lark transformer that reads documents into :class:`.nodes.Definitions`,
3. hand those to :func:`.lowering.to_eds`, and list the function in :data:`FRONTENDS`.

The command line offers whatever is listed here.
"""

from collections.abc import Callable

from .antlr import antlr_to_eds
from .ebnf import ebnf_to_eds, w3c_to_eds
from .lark_lang import lark_to_eds
from .regex import parse_regex

FRONTENDS: dict[str, Callable[[str, str], str]] = {
    "eds": lambda source, filename: source,
    "ebnf": ebnf_to_eds,
    "lark": lark_to_eds,
    "w3c": w3c_to_eds,
    "antlr": antlr_to_eds,
}

__all__ = [
    "FRONTENDS",
    "antlr_to_eds",
    "convert_to_eds",
    "ebnf_to_eds",
    "lark_to_eds",
    "parse_regex",
    "w3c_to_eds",
]


def convert_to_eds(source: str, language: str, filename: str = "<grammar>") -> str:
    """Translate a grammar from one of the :data:`FRONTENDS` languages to EDS text."""
    if language not in FRONTENDS:
        raise ValueError(f"unknown grammar language {language!r}; use {', '.join(FRONTENDS)}")
    return FRONTENDS[language](source, filename)
