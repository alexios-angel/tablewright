"""The ANTLR v4 frontend.

The same caveat applies as for Lark: lexer rules are recognized character by character, by the
grammar itself. Whatever would change the recognized language is refused, and whatever only feeds
code in the target language is dropped with a warning.
"""

import re
from functools import cache
from textwrap import shorten

from lark import Discard, Lark, Token, Transformer, v_args

from ..chartools import Escapes, char_class, char_span
from ..errors import GrammarError
from ..logutil import logger
from ..parsing import parse_document
from ..symbols import Action, CharSet
from .lowering import to_eds
from .nodes import ANY_CHAR, EMPTY, Alt, Complement, Definitions, Name, Node, Seq, Text, quantified

_ESCAPES = Escapes(
    r"\\u[0-9a-fA-F]{4}|\\u\{[0-9a-fA-F]+\}",
    named={"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f"},
    reserved="upP",
)
_MODE_COMMANDS = {"mode", "pushMode", "popMode", "more"}


def antlr_to_eds(source: str, filename: str = "<antlr>") -> str:
    """Translate an ANTLR v4 grammar to EDS."""
    reader = _Reader()
    parse_document(_parser(), reader, source, filename)
    return to_eds(reader.definitions)


@cache
def _parser() -> Lark:
    return Lark.open("antlr.lark", rel_to=__file__, parser="lalr")


@v_args(inline=True)
class _Reader(Transformer):
    """Collects the definitions of a document."""

    def __init__(self) -> None:
        super().__init__()
        self.definitions = Definitions()

    def _discard(self, *_):
        return Discard

    grammar_declaration = _discard
    channels = _discard
    element_options = _discard
    label = _discard

    def tokens(self, *names: Token):
        self.definitions.declared.update(map(str, names))
        return Discard

    def import_(self, *_):
        raise GrammarError(
            "'import' pulls rules from another grammar file; inline them instead, because "
            "Tablewright reads one self-contained grammar"
        )

    def mode(self, *_):
        raise GrammarError(
            "lexer modes change tokenization itself and cannot be translated; flatten the grammar "
            "to a single mode"
        )

    def rule_arguments(self, arguments: Token):
        raise GrammarError(
            f"rule arguments, returns and locals exist to feed target-language code and cannot be "
            f"translated: {arguments}"
        )

    def parser_rule(self, name: Token, *options_and_expression):
        self.definitions.rules.append((str(name), options_and_expression[-1]))
        return Discard

    def lexer_rule(self, *fragment_name_expression):
        # A fragment is a lexer rule like any other here.
        name, expression = fragment_name_expression[-2:]
        self.definitions.terminals.append((str(name), expression))
        return Discard

    def alternatives(self, *branches: Node):
        return Alt(branches)

    def sequence(self, *items: Node):
        return Seq(tuple(item for item in items if item != EMPTY))

    def command(self, name: Token, *_):
        if name in _MODE_COMMANDS:
            raise GrammarError(
                f"the lexer command -> {name} switches lexer modes, which change tokenization "
                "itself and cannot be translated"
            )
        logger.warning(
            "the lexer command -> %s is parsed but not applied: CTLL grammars read characters "
            "directly (weave optional whitespace into the rules instead)",
            name,
        )
        return Discard

    def embedded_action(self, block: Token, predicate: Token | None = None):
        if predicate:
            raise GrammarError(
                "semantic predicates {...}? change what is recognized and cannot be translated"
            )
        name = block[1:-1].strip()
        if re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", name):  # a Tablewright action, not code
            return Action(name)
        logger.warning(
            "embedded {...} code has no compile-time counterpart and was dropped: %s",
            shorten(block, 40, placeholder="..."),
        )
        return Discard

    def labeled(self, _label: Token, _operator: Token, node: Node):
        return node

    def quantified(self, node: Node, suffix: Token | None = None):
        # A second '?' makes the suffix non-greedy, which does not change what matches.
        return quantified(node, suffix[0]) if suffix else node

    def group(self, expression: Node):
        return expression

    def name(self, name: Token):
        # The end of the input is implicit in a CTLL grammar.
        return EMPTY if name == "EOF" else Name(str(name))

    def string(self, token: Token):
        return Text(_ESCAPES.text(token[1:-1]))

    def char_range(self, low: Token, high: Token):
        ends = (_ESCAPES.text(token[1:-1]) for token in (low, high))
        return CharSet(char_span(*ends, f"{low}..{high}"))

    def char_class(self, token: Token):
        members = _ESCAPES.decode(token[1:-1])
        if not members:
            raise GrammarError(f"empty character set {token}")
        return CharSet(char_class(members, token))

    def dot(self):
        return ANY_CHAR

    def complement(self, node: Node):
        return Complement(node)
