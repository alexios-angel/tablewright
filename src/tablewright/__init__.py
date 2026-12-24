"""Tablewright: a (q)LL(1) parser generator targeting CTLL.

Tablewright turns a compact, human-readable grammar (native EDS, ISO or W3C EBNF, Lark or ANTLR)
into the C++ header of ``rule(...)`` overloads that drives CTLL, the compile-time LL(1) parser at
the heart of Hana Dusikova's Compile-Time Regular Expressions library. It is an independent,
open-source re-implementation of Hana's closed-source Desatomat tool; see the README for
attribution, the input dialects and the full option reference.

A grammar passes through these modules in order::

    frontends -> gramparse -> transforms -> optimize -> analysis -> generators

``pipeline`` runs them, for the command line in ``cli`` as well as for the library, whose entry
point is :func:`generate`.

:author: Alexios Angel <47127132+alexios-angel@users.noreply.github.com>
:license: MIT
"""

from .cli import main, main_cli
from .errors import GrammarError, RegexSyntaxError
from .frontends import (
    antlr_to_eds,
    convert_to_eds,
    ebnf_to_eds,
    lark_to_eds,
    parse_regex,
    w3c_to_eds,
)
from .generators import Options
from .pipeline import generate

__all__ = [
    "GrammarError",
    "Options",
    "RegexSyntaxError",
    "antlr_to_eds",
    "convert_to_eds",
    "ebnf_to_eds",
    "generate",
    "lark_to_eds",
    "main",
    "main_cli",
    "parse_regex",
    "w3c_to_eds",
]
