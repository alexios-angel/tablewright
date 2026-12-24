"""The EBNF frontends: ISO/IEC 14977 style, and the notation of the W3C's XML specification.

Their documents are parsed with different grammars, but read by the same transformer.
"""

import re
from functools import cache, reduce

from lark import Lark, Token, Transformer, v_args

from ..chartools import PYTHON_ESCAPES, char_class, code_point
from ..errors import GrammarError
from ..parsing import parse_document
from ..symbols import Action, CharSet
from .lowering import to_eds
from .nodes import (
    Alt,
    Definitions,
    Difference,
    Name,
    Node,
    Repeat,
    Seq,
    Text,
    UpTo,
    quantified,
    repeat_between,
)

_W3C_CHAR = re.compile(r"#x[0-9a-fA-F]{1,6}|.", re.DOTALL)


def ebnf_to_eds(source: str, filename: str = "<ebnf>") -> str:
    """Translate ISO 14977 style EBNF to EDS."""
    return _translate(_parser("ebnf.lark", "lalr"), source, filename)


def w3c_to_eds(source: str, filename: str = "<w3c-ebnf>") -> str:
    """Translate W3C style EBNF to EDS."""
    return _translate(_parser("w3c.lark", "earley"), source, filename)


def _translate(parser: Lark, source: str, filename: str) -> str:
    rules = parse_document(parser, _Reader(), source, filename)
    return to_eds(Definitions(rules), empty_names={"epsilon", "empty"})


@cache
def _parser(grammar: str, algorithm: str) -> Lark:
    return Lark.open(grammar, rel_to=__file__, parser=algorithm)


@v_args(inline=True)
class _Reader(Transformer):
    """Builds the rules of a document, in either notation."""

    def start(self, *rules: tuple[str, Node]):
        return list(rules)

    def rule(self, name: Token, expression: Node):
        return str(name), expression

    def alternatives(self, *branches: Node):
        return Alt(branches)

    def sequence(self, *items: Node):
        return Seq(items)

    def difference(self, node: Node, *excluded: Node):
        return reduce(Difference, excluded, node)

    def quantified(self, node: Node, quantifier: Token | None = None):
        return quantified(node, str(quantifier)) if quantifier else node

    def group(self, expression: Node):
        return expression

    def name(self, name: Token):
        return Name(str(name))

    def action(self, token: Token):
        return Action(token[1:-1])

    # Only in the ISO notation.

    def counted(self, count: Token, node: Node):
        return repeat_between(node, int(count), int(count))

    def optional(self, expression: Node):
        return UpTo(1, expression)

    def repeat(self, expression: Node):
        return Repeat(expression, "*")

    def string(self, token: Token):
        return Text(PYTHON_ESCAPES.text(token[1:-1]))

    # Only in the W3C notation, where strings and classes have no escapes but #xNN.

    def raw_string(self, token: Token):
        return Text(token[1:-1])

    def hex_reference(self, token: Token):
        return CharSet(frozenset(code_point(token)))

    def char_class(self, token: Token):
        body = token[1:-1]
        spellings = _W3C_CHAR.findall(body.removeprefix("^"))
        if not spellings:
            raise GrammarError(f"empty character class {token}")
        members = [(code_point(s), True) if len(s) > 1 else (s, False) for s in spellings]
        return CharSet(char_class(members, token), negated=body.startswith("^"))
