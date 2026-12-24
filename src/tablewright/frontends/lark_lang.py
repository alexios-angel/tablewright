"""The Lark frontend.

Rules and terminals keep their meaning, but CTLL has no lexer. A terminal is recognized character
by character like everything else, so the grammar has to be (q)LL(1) at the level of characters,
and there is no longest match to tell overlapping terminals apart.
"""

from functools import cache

from lark import Discard, Lark, Token, Transformer, v_args

from ..chartools import PYTHON_ESCAPES, char_span
from ..errors import GrammarError
from ..logutil import logger
from ..parsing import parse_document
from ..symbols import Action, CharSet
from .lowering import to_eds
from .nodes import Alt, Definitions, Name, Node, Regex, Seq, Text, UpTo, quantified, repeat_between


def lark_to_eds(source: str, filename: str = "<lark>") -> str:
    """Translate a Lark grammar to EDS."""
    reader = _Reader()
    parse_document(_parser(), reader, source, filename)
    if reader.has_ignore:
        logger.warning(
            "%%ignore is parsed but not applied: CTLL grammars read characters directly (there is "
            "no token stream to filter), so weave optional whitespace into the rules instead"
        )
    # Lark starts at the rule called start, wherever it is.
    reader.definitions.rules.sort(key=lambda rule: rule[0] != "start")
    return to_eds(reader.definitions)


@cache
def _parser() -> Lark:
    return Lark.open("lark_lang.lark", rel_to=__file__, parser="lalr")


@v_args(inline=True)
class _Reader(Transformer):
    """Collects the definitions of a document."""

    def __init__(self) -> None:
        super().__init__()
        self.definitions = Definitions()
        self.has_ignore = False

    def _discard(self, *_):
        return Discard

    # An alias only names a branch of Lark's parse tree. Names that %import brings in stay
    # undefined, which is reported if they are used.
    priority = _discard
    import_ = _discard

    def rule(self, name: Token, expression: Node):
        # A leading '?' or '!' only shapes Lark's parse tree.
        self.definitions.rules.append((name.lstrip("?!"), expression))
        return Discard

    def token(self, name: Token, expression: Node):
        self.definitions.terminals.append((str(name), expression))
        return Discard

    def ignore(self, *_):
        self.has_ignore = True
        return Discard

    def declare(self, *names: Name):
        self.definitions.declared.update(name.name for name in names)
        return Discard

    def rule_params(self, *names: Token | None):
        if any(names):
            raise GrammarError("Lark templates are not supported")
        return Discard

    token_params = rule_params

    def template_usage(self, *_):
        raise GrammarError("Lark templates are not supported")

    def alternatives(self, *branches: Node):
        return Alt(branches)

    def aliased(self, expression: Node, _alias: Token):
        return expression

    def sequence(self, *items: Node):
        return Seq(items)

    def quantified(self, node: Node, quantifier: Token):
        return quantified(node, str(quantifier))

    def counted(self, node: Node, minimum: Token, maximum: Token | None):
        low, high = int(minimum), int(maximum or minimum)
        if not 0 <= low <= high:
            raise GrammarError(f"the repetition ~ {low}..{high} needs 0 <= min <= max")
        return repeat_between(node, low, high)

    def optional(self, expression: Node):
        return UpTo(1, expression)

    def action(self, name: Name):
        return Action(name.name)

    def name(self, name: Token):
        return Name(str(name))

    def string(self, token: Token):
        return Text(_decode(token), ignore_case=token.endswith("i"))

    def regex(self, token: Token):
        pattern, _, flags = token[1:].rpartition("/")
        return Regex(pattern, flags)

    def literal_range(self, low: Token, high: Token):
        return CharSet(char_span(_decode(low), _decode(high), f"{low}..{high}"))


def _decode(string: Token) -> str:
    return PYTHON_ESCAPES.text(string.removesuffix("i")[1:-1])
