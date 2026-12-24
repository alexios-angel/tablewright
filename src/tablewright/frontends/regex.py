r"""Regular expressions, read into the frontends' expressions.

Lark terminals are regular expressions, and EDS has no such thing, so they have to be taken
apart. Only what defines a language is translatable. Whatever selects a *position* in the input,
such as an anchor or a lookaround, has no counterpart in a grammar rule and is refused with an
explanation. Lazy markers are ignored: they change which match is preferred, not which strings
match.
"""

import re
from functools import cache

from lark import Lark, Token, Transformer, v_args
from lark.exceptions import UnexpectedCharacters, UnexpectedEOF
from lark.tree import Meta

from ..chartools import NAMED_ESCAPES, char_span, code_point, fold_case
from ..errors import GrammarError, RegexSyntaxError
from ..parsing import transform
from ..symbols import CharSet
from .nodes import ANY_CHAR, EMPTY, Alt, Node, Seq, quantified, repeat_between

# A larger counted repetition would explode the grammar.
_MAX_COUNT = 512

_DIGITS = "0123456789"
_SHORTHANDS = {
    "d": frozenset(_DIGITS),
    "w": frozenset(f"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ{_DIGITS}_"),
    "s": frozenset(" \t\r\n\f\v"),
}
_HEX_DIGITS = {"x": 2, "u": 4, "U": 8}
_NO_BACKREFERENCES = "backreferences are not regular and cannot become grammar rules"
_NO_ANCHORS = (
    "an anchor has no meaning in a grammar rule; remove it (grammar symbols already match whole "
    "tokens)"
)

# With the x flag, whitespace and comments only count when escaped or in a [...] class.
_VERBOSE_NOISE = re.compile(r"(\\.|\[\^?\]?(?:\\.|[^\]\\])*\])|[ \t\n\r\f\v]+|#[^\n]*", re.DOTALL)


@cache
def parse_regex(pattern: str, flags: str = "") -> Node:
    r"""Parse a regular expression, given without its slashes.

    Supported are literals, ``.``, classes with ranges, negation and the ``\d \w \s`` shorthands,
    hex escapes, plain, named and non-capturing groups, ``|``, the quantifiers ``? * +`` and
    ``{n,m}``, and the flags ``i``, ``s`` and ``x``.

    Raises:
        RegexSyntaxError: For a syntax error, or a construct no grammar rule can express.
    """
    if unknown := set(flags) - set("imsxlu"):
        raise RegexSyntaxError(pattern, 0, f"unknown regex flag {min(unknown)!r}")
    if "l" in flags:
        raise RegexSyntaxError(pattern, 0, "the locale flag /l has no compile-time meaning")
    if "x" in flags:
        pattern = _VERBOSE_NOISE.sub(lambda match: match[1] or "", pattern)
    try:
        tree = _parser().parse(pattern)
    except UnexpectedCharacters as error:
        position = error.pos_in_stream or 0
        raise RegexSyntaxError(pattern, position, "cannot parse the pattern here") from error
    except UnexpectedEOF as error:
        raise RegexSyntaxError(pattern, len(pattern), "the pattern is incomplete") from error
    return transform(_Reader(pattern, flags), tree)


@cache
def _parser() -> Lark:
    return Lark.open("regex.lark", rel_to=__file__, propagate_positions=True)


@v_args(inline=True)
class _Reader(Transformer):
    """Builds the expression. This is where the ``i`` and ``s`` flags apply."""

    def __init__(self, pattern: str, flags: str) -> None:
        super().__init__()
        self._pattern = pattern
        self._ignore_case = "i" in flags
        self._dot_matches_newline = "s" in flags

    def _error(self, where: Token | Meta, message: str) -> RegexSyntaxError:
        return RegexSyntaxError(self._pattern, where.start_pos or 0, message)

    def _charset(self, chars: frozenset[str], negated: bool = False) -> CharSet:
        return CharSet(fold_case(chars) if self._ignore_case else chars, negated)

    def alternation(self, *branches: Node):
        return Alt(branches)

    def sequence(self, *terms: Node):
        items = tuple(term for term in terms if term != EMPTY)
        return items[0] if len(items) == 1 else Seq(items)

    def quantified(self, node: Node, quantifier: Token, mode: Token | None = None):
        if mode == "+":
            raise self._error(
                mode, "possessive quantifiers change the matched language and are not supported"
            )
        if quantifier.type == "QUANT":
            return quantified(node, str(quantifier))
        minimum, comma, maximum = quantifier[1:-1].partition(",")
        low = int(minimum)
        high = int(maximum) if maximum else None if comma else low
        if high is not None and high < low:
            raise self._error(quantifier, "bad repeat interval: max is below min")
        if max(low, high or 0) > _MAX_COUNT:
            raise self._error(
                quantifier, f"counted repetition beyond {_MAX_COUNT} would explode the grammar"
            )
        return repeat_between(node, low, high)

    def group(self, *modifier_and_body):
        *modifiers, body = modifier_and_body
        if not modifiers or modifiers[0] == "?:" or re.fullmatch(r"\?P<\w+>", modifiers[0]):
            return body
        modifier = modifiers[0]
        if modifier.startswith("?#"):
            return EMPTY
        if modifier.startswith("?P="):
            raise self._error(modifier, _NO_BACKREFERENCES)
        if modifier in ("?=", "?!", "?<=", "?<!"):
            raise self._error(modifier, "lookarounds cannot be translated to a grammar")
        raise self._error(
            modifier, "unsupported (?...) group: inline flags and conditionals are not translatable"
        )

    def char(self, char: Token):
        return self._charset(frozenset(char))

    def dot(self):
        return ANY_CHAR if self._dot_matches_newline else CharSet(frozenset("\n"), negated=True)

    def anchor(self, token: Token):
        raise self._error(token, _NO_ANCHORS)

    def backreference(self, token: Token):
        raise self._error(token, _NO_BACKREFERENCES)

    def escape(self, token: Token):
        charset = self._decode(token)
        return self._charset(charset.chars, charset.negated)

    def _decode(self, token: Token) -> CharSet:
        """Return what an escape stands for, before the ``i`` flag applies."""
        letter = token[1]
        if token.type != "ESC":  # one of the hex forms
            try:
                return CharSet(frozenset(code_point(token)))
            except GrammarError as error:
                raise self._error(token, str(error)) from None
        if letter.lower() in _SHORTHANDS:
            return CharSet(_SHORTHANDS[letter.lower()], negated=letter.isupper())
        if letter in NAMED_ESCAPES:
            return CharSet(frozenset(NAMED_ESCAPES[letter]))
        if letter in _HEX_DIGITS:
            raise self._error(token, f"\\{letter} needs exactly {_HEX_DIGITS[letter]} hex digits")
        if letter == "N":
            raise self._error(token, r"named escapes \N{...} are not supported")
        if letter in "ABZ":
            raise self._error(token, _NO_ANCHORS)
        if letter.isdigit():
            raise self._error(token, _NO_BACKREFERENCES)
        return CharSet(frozenset(letter))

    # Inside [...], everything is a set of characters until the class as a whole is known.

    def positive_class(self, chars: frozenset[str]):
        return self._charset(chars)

    def negative_class(self, chars: frozenset[str]):
        return self._charset(chars, negated=True)

    def members(self, *members: frozenset[str]):
        return frozenset().union(*members)

    def member(self, char: Token):
        return frozenset(char)

    def class_escape(self, token: Token):
        charset = self._decode(token)
        if charset.negated:
            raise self._error(
                token,
                "a negated shorthand inside [...] is not supported; rewrite the class explicitly",
            )
        return charset.chars

    @v_args(inline=True, meta=True)
    def span(self, meta: Meta, low: frozenset[str], high: frozenset[str]):
        if len(low) > 1 or len(high) > 1:
            raise self._error(meta, "a class shorthand cannot bound a range")
        try:
            return char_span(*low, *high, "the class")
        except GrammarError as error:
            raise self._error(meta, str(error)) from None
