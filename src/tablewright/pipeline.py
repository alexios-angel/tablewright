"""From a grammar to generated code: one sequence of stages for command line and library."""

from dataclasses import dataclass

from .analysis import ParseTable, build_parse_table
from .frontends import convert_to_eds
from .generators import GENERATORS, Options, Output
from .gramparse import parse_gram
from .logutil import StageLog, logger
from .report import format_grammar, format_table
from .symbols import Grammar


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
