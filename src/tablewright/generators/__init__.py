"""The output formats.

A generator is a function from a grammar, its parse table and the options to an :class:`Output`.
To add one, write it in a module of its own and list it in :data:`GENERATORS`; the command line
offers whatever is listed here.
"""

from collections.abc import Callable

from ..analysis import ParseTable
from ..symbols import Grammar
from .base import Options, Output
from .cpp_ctll import generate_cpp_ctll

type Generator = Callable[[Grammar, ParseTable, Options], Output]

GENERATORS: dict[str, Generator] = {
    "cpp_ctll_v2": generate_cpp_ctll,
}

__all__ = ["GENERATORS", "Generator", "Options", "Output"]
