"""From a grammar to generated code: one sequence of stages for command line and library.

A pass is a function from a grammar to an equivalent grammar. To add one, write it in
``transforms`` and list it in :data:`NORMALIZATION`.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import NamedTuple

from .analysis import ParseTable, build_parse_table
from .frontends import convert_to_eds
from .generators import GENERATORS, Options, Output
from .gramparse import parse_gram
from .logutil import StageLog, logger
from .optimize import optimize
from .report import format_grammar, format_table
from .symbols import Grammar
from .transforms import (
    eliminate_left_recursion,
    inline_character_classes,
    left_factor,
    resolve_other,
)


class Pass(NamedTuple):
    """A step that every grammar goes through."""

    title: str
    result: str  # what --dump-stages calls the grammar afterwards
    run: Callable[[Grammar], Grammar]


NORMALIZATION = (
    Pass("Eliminating left recursion", "no-left-recursion", eliminate_left_recursion),
    Pass("Left factoring", "factored", left_factor),
    # Needs the alternatives of each position factored apart.
    Pass("Resolving 'other'", "other-resolved", resolve_other),
    # Inlining a class can copy beginnings, so it must not feed another round of factoring.
    Pass("Inlining character classes", "classes-inlined", inline_character_classes),
)


@dataclass(frozen=True, slots=True)
class Compiled:
    """The final grammar, its parse table, and the code generated from them."""

    grammar: Grammar
    table: ParseTable
    output: Output


def compile_grammar(
    grammar: Grammar, options: Options | None = None, log: StageLog | None = None
) -> Compiled:
    """Run every stage after parsing.

    Raises:
        GrammarError: If the grammar does not fit the parser model.
    """
    options = options or Options()
    log = log or StageLog()
    log.record("original.gram.txt", format_grammar(grammar))
    for title, result, run in NORMALIZATION:
        with log.stage(title):
            grammar = run(grammar)
            logger.info("%s", grammar)
        log.record(f"{result}.gram.txt", format_grammar(grammar))
    if options.optimization:
        with log.stage(f"Optimizing (-O{options.optimization})"):
            grammar = optimize(grammar, options.optimization)
            logger.info("%s", grammar)
        log.record("optimized.gram.txt", format_grammar(grammar))
    with log.stage("Building the parse table"):
        table = build_parse_table(grammar, q_grammar=options.q_grammar)
        logger.info("%d transitions", sum(map(len, table.transitions.values())))
    log.record("parse-table.txt", format_table(table))
    with log.stage("Generating code"):
        output = GENERATORS[options.generator](grammar, table, options)
    log.record("output.txt", output.text)
    return Compiled(grammar, table, output)


def generate(source: str, options: Options | None = None, *, language: str = "eds") -> str:
    """Return the code generated for a grammar: the library's equivalent of a command-line run."""
    return compile_grammar(parse_gram(convert_to_eds(source, language)), options).output.text
