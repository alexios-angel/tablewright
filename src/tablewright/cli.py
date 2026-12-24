"""The command line."""

import argparse
import json
import logging
import os
import re
import sys
from collections.abc import Sequence
from importlib.metadata import metadata
from pathlib import Path
from typing import NoReturn

from .errors import GrammarError
from .frontends import FRONTENDS, convert_to_eds
from .generators import GENERATORS, Options
from .gramparse import parse_gram
from .logutil import TRACE, StageLog, configure_logging, logger
from .optimize import LEVELS
from .pipeline import compile_grammar
from .report import analyze, debug_document, explain, format_health

_ABOUT = metadata("tablewright")  # what pyproject.toml says
_LOG_LEVELS = {
    "trace": TRACE,
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warn": logging.WARNING,
    "error": logging.ERROR,
    "critical": logging.CRITICAL,
}
_STDIN = Path("-")
_DEFAULT_NAME = "grammar"  # for output whose name cannot be derived from the input's


def _input_file(text: str) -> Path:
    path = Path(text)
    if path != _STDIN and (path.is_dir() or not os.access(path, os.R_OK)):
        raise argparse.ArgumentTypeError(f"the file {text} does not exist or cannot be read")
    return path


def _output_path(text: str) -> Path:
    path = Path(text)
    if not path.parent.is_dir():
        raise argparse.ArgumentTypeError(f"neither {text} nor its parent directory exists")
    return path


def _cpp_identifier(text: str) -> str:
    if not re.fullmatch(r"[_a-zA-Z][_a-zA-Z0-9]*", text):
        raise argparse.ArgumentTypeError(f"{text!r} is not a valid C++ identifier")
    return text


def _build_parser() -> argparse.ArgumentParser:
    links = [link.replace(", ", ": ") for link in _ABOUT.get_all("Project-URL", [])]
    author, terms = _ABOUT["Author-email"], _ABOUT["License-Expression"]
    parser = argparse.ArgumentParser(
        prog="tablewright",
        description="A parser generator that turns a grammar into a C++ header for CTLL.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="\n".join([f"Author: {author}", *links, f"License: {terms}"]),
    )
    parser.add_argument("--version", "-v", action="version", version=_ABOUT["Version"])
    parser.add_argument(
        "--syntax",
        action="store_true",
        help="print a quick reference for the .gram dialect and exit",
    )

    _add_file_options(parser)
    _add_code_options(parser)
    _add_inspection_options(parser)
    _add_logging_options(parser)
    return parser


def _add_file_options(parser: argparse.ArgumentParser) -> None:
    files = parser.add_argument_group("input and output")
    files.add_argument("path", nargs="?", type=_input_file, help="same as --input")
    files.add_argument("--input", type=_input_file, help='the grammar, or "-" for standard input')
    files.add_argument(
        "--lang",
        choices=FRONTENDS,
        default="eds",
        help="the language of the grammar (default: eds, the native .gram dialect); w3c is the "
        "XML specification's EBNF, antlr is ANTLR v4",
    )
    files.add_argument(
        "--output",
        type=_output_path,
        default=Path("."),
        help="the directory to write to, or a file (default: the current directory)",
    )
    files.add_argument(
        "--emit-eds",
        metavar="PATH",
        help='also write the grammar as EDS to PATH, or "-" for standard output; with --check, '
        "this converts a grammar without generating code",
    )


def _add_code_options(parser: argparse.ArgumentParser) -> None:
    code = parser.add_argument_group(
        "generated code", "Names that are not given are derived from the name of the input file."
    )
    code.add_argument(
        "--generator",
        choices=GENERATORS,
        default=Options().generator,
        help="(default: %(default)s)",
    )
    code.add_argument("--fname", "--cfg:fname", type=Path, help="name of the header file")
    code.add_argument("--namespace", "--cfg:namespace", type=_cpp_identifier, help="C++ namespace")
    code.add_argument("--guard", "--cfg:guard", type=_cpp_identifier, help="header guard macro")
    code.add_argument(
        "--grammar-name",
        "--cfg:grammar_name",
        type=_cpp_identifier,
        help="name of the grammar struct",
    )
    for level, effect in enumerate(LEVELS):
        code.add_argument(
            f"-O{level}",
            dest="optimization",
            action="store_const",
            const=level,
            default=0,
            help=effect,
        )
    code.add_argument(
        "--range-lookaheads",
        action="store_true",
        help="write consecutive lookahead characters as ctll::range instead of one ctll::set",
    )
    code.add_argument(
        "--q",
        dest="q_grammar",
        action="store_true",
        default=True,
        help="accept a Q-grammar, in which a shift wins over an empty production (default)",
    )
    code.add_argument(
        "--no-q", "--strict", dest="q_grammar", action="store_false", help="require classic LL(1)"
    )
    code.add_argument("--ll", action="store_true", help="accepted for compatibility; always on")


def _add_inspection_options(parser: argparse.ArgumentParser) -> None:
    inspect = parser.add_argument_group("inspecting a grammar")
    inspect.add_argument(
        "--check",
        "--validate",
        action="store_true",
        help="report problems without writing any code; exits nonzero if there are any",
    )
    inspect.add_argument(
        "--analyze",
        action="store_true",
        help="report nullable, unreachable and unproductive nonterminals, unused terminals and "
        "duplicate productions",
    )
    inspect.add_argument(
        "--explain",
        metavar="NONTERMINAL",
        help="show the productions, FIRST and FOLLOW, parse-table row and generated rules of a "
        "nonterminal, and exit",
    )
    inspect.add_argument(
        "--dump-stages",
        type=Path,
        metavar="DIR",
        help="write the grammar after every stage to text files in DIR",
    )
    inspect.add_argument(
        "--debug-json",
        type=Path,
        metavar="PATH",
        help="write FIRST, FOLLOW, the parse table, terminal names and analysis as JSON",
    )
    inspect.add_argument("--stats", action="store_true", help="print how long each stage took")


def _add_logging_options(parser: argparse.ArgumentParser) -> None:
    logs = parser.add_argument_group("logging")
    logs.add_argument("--quiet", "-q", action="store_true", help="only log errors")
    logs.add_argument("--verbose", action="store_true", help="also log what every stage produces")
    logs.add_argument("--trace", action="store_true", help="also log every single rewrite")
    logs.add_argument("--log", "-l", choices=_LOG_LEVELS, help="set the log level explicitly")
    logs.add_argument("--log-file", type=Path, help="write a log with timestamps to this file too")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """Parse the command line, and derive the names that it leaves out from the input file."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.path and args.input:
        parser.error("give the grammar as --input or on its own, not both")
    args.input = args.input or args.path
    if not args.input and not args.syntax:
        parser.error("the following argument is required: --input")

    stem = _DEFAULT_NAME if args.input in (None, _STDIN) else args.input.stem
    identifier = _to_identifier(stem)
    args.namespace = args.namespace or identifier
    args.grammar_name = args.grammar_name or identifier
    args.guard = args.guard or f"{identifier.upper()}_HPP"
    args.fname = args.fname or Path(f"{identifier}.hpp")
    return args


def _to_identifier(text: str) -> str:
    identifier = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or _DEFAULT_NAME
    return f"_{identifier}" if identifier[0].isdigit() else identifier


def _log_level(args: argparse.Namespace) -> int:
    if args.trace:
        return TRACE
    if args.verbose:
        return logging.DEBUG
    if args.log:
        return _LOG_LEVELS[args.log]
    return logging.ERROR if args.quiet else logging.INFO


def _options(args: argparse.Namespace) -> Options:
    return Options(
        namespace=args.namespace,
        guard=args.guard,
        grammar_name=args.grammar_name,
        optimization=args.optimization,
        q_grammar=args.q_grammar,
        range_lookaheads=args.range_lookaheads,
        generator=args.generator,
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the generator and return the exit status."""
    args = parse_args(argv)
    if args.syntax:
        print(Path(__file__).with_name("syntax.txt").read_text(encoding="utf-8"))
        return 0
    configure_logging(_log_level(args), args.log_file)
    logger.debug("Tablewright %s: %s", _ABOUT["Version"], args)

    name = "<stdin>" if args.input == _STDIN else str(args.input)
    source = sys.stdin.read() if args.input == _STDIN else args.input.read_text(encoding="utf-8")
    options = _options(args)
    log = StageLog(args.dump_stages)
    with log.stage(f"Reading {name} ({args.lang})"):
        eds = convert_to_eds(source, args.lang, name)
        if args.emit_eds:  # first, so that it is there to look at if a later stage fails
            _write(
                args.emit_eds,
                f"# Normalized EDS grammar written by Tablewright {_ABOUT['Version']}\n"
                f"# from {name} (--lang={args.lang})\n\n{eds.rstrip()}\n",
            )
        grammar = parse_gram(eds, name)
        logger.info("%s, %d actions", grammar, len(grammar.actions))
    if args.analyze:
        logger.info("\n%s", format_health(analyze(grammar)))

    compiled = compile_grammar(grammar, options, log)
    if args.explain:
        logger.info("\n%s", explain(args.explain, compiled))
        return 0
    if args.check:
        model = "Q-grammar" if options.q_grammar else "LL(1) grammar"
        logger.info("Grammar OK: %s is a valid %s", name, model)
        return 0

    _write(args.output / args.fname if args.output.is_dir() else args.output, compiled.output.text)
    if args.debug_json:
        document = debug_document(compiled, analyze(grammar), options)
        _write(args.debug_json, json.dumps(document, indent=2, sort_keys=True) + "\n")
    if args.stats:
        log.summarize()
    return 0


def _write(path: Path | str, text: str) -> None:
    """Write a file, or to standard output if ``path`` is ``-``."""
    if path == "-":
        print(text, end="")
    else:
        Path(path).write_text(text, encoding="utf-8")
        logger.info("Wrote %s", path)


def main_cli(argv: Sequence[str] | None = None) -> NoReturn:
    """Run the console script. A traceback from here means a bug in Tablewright, not a grammar."""
    try:
        status = main(argv)
    except (GrammarError, OSError, UnicodeDecodeError) as error:
        logger.error("error: %s", error)
        status = 1
    sys.exit(status)
