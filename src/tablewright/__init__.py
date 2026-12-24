"""Tablewright: a (q)LL(1) parser generator targeting CTLL.

Tablewright turns a compact, human-readable grammar (native EDS, ISO or W3C EBNF, Lark or ANTLR)
into the C++ header of ``rule(...)`` overloads that drives CTLL, the compile-time LL(1) parser at
the heart of Hana Dusikova's Compile-Time Regular Expressions library. It is an independent,
open-source re-implementation of Hana's closed-source Desatomat tool; see the README for
attribution, the input dialects and the full option reference.

:author: Alexios Angel <47127132+alexios-angel@users.noreply.github.com>
:license: MIT
"""

from .errors import GrammarError

__all__ = [
    "GrammarError",
]
