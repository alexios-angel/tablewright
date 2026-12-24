"""Characters: escapes, spans, case folding and contiguous runs."""

import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from itertools import groupby

from .errors import GrammarError

type DecodedChar = tuple[str, bool]  # the character, and whether it was written as an escape

NAMED_ESCAPES = {
    "n": "\n", "t": "\t", "r": "\r", "f": "\f", "v": "\v", "0": "\0", "a": "\a", "b": "\b",
}  # fmt: skip


def code_point(escape: str) -> str:
    r"""Decode an escape that spells a code point in hex: ``\x41``, ``\u{41}``, ``#x41``."""
    value = int(escape[2:].strip("{}"), 16)
    if value > sys.maxunicode:
        raise GrammarError(f"the escape {escape} is beyond the last code point U+10FFFF")
    return chr(value)


class Escapes:
    r"""How one input language spells the characters it cannot write directly.

    ``code_points`` is the pattern of its hex escapes and ``named`` its one-letter ones. Any other
    escaped character stands for itself, except the letters in ``reserved``: those only mean
    something as part of a longer escape, so meeting one alone is an error.
    """

    def __init__(self, code_points: str, named: Mapping[str, str], reserved: str = "") -> None:
        self._token = re.compile(rf"({code_points})|\\(.)|(.)", re.DOTALL)
        self._named = named
        self._reserved = reserved

    def decode(self, text: str) -> list[DecodedChar]:
        """Split ``text`` into the characters it denotes."""
        decoded = []
        for match in self._token.finditer(text):
            code, escaped, plain = match.groups()
            if code:
                decoded.append((code_point(code), True))
            elif plain:
                decoded.append((plain, False))
            elif escaped in self._reserved:
                raise GrammarError(
                    f"the escape \\{escaped} in {text!r} is incomplete or unsupported"
                )
            else:
                decoded.append((self._named.get(escaped, escaped), True))
        return decoded

    def text(self, text: str) -> str:
        """Return the characters ``text`` denotes as one string."""
        return "".join(char for char, _ in self.decode(text))


EDS_ESCAPES = Escapes(r"\\x[0-9a-fA-F]{2}|\\u\{[0-9a-fA-F]{1,6}\}", NAMED_ESCAPES)
PYTHON_ESCAPES = Escapes(r"\\x[0-9a-fA-F]{2}|\\u[0-9a-fA-F]{4}|\\U[0-9a-fA-F]{8}", NAMED_ESCAPES)


def char_span(low: str, high: str, where: str) -> frozenset[str]:
    """Return every character from ``low`` to ``high``; ``where`` names them in an error."""
    if len(low) != 1 or len(high) != 1:
        raise GrammarError(f"the range {where} needs single-character endpoints")
    if low > high:
        raise GrammarError(f"the range {low!r}-{high!r} in {where} is reversed")
    return frozenset(map(chr, range(ord(low), ord(high) + 1)))


def char_class(items: Sequence[DecodedChar], where: str) -> frozenset[str]:
    """Collect the members of a ``[...]`` class body, in which ``a-z`` is a span.

    A dash is literal when it was escaped, or when it has nothing on one side.
    """
    chars: set[str] = set()
    index = 0
    while index < len(items):
        low, _ = items[index]
        if index + 2 < len(items) and items[index + 1] == ("-", False):
            chars |= char_span(low, items[index + 2][0], where)
            index += 3
        else:
            chars.add(low)
            index += 1
    return frozenset(chars)


def fold_case(chars: Iterable[str]) -> frozenset[str]:
    """Return ``chars`` with the upper- and lowercase form of every member.

    A form of several characters, like the ``SS`` of ``ß``, is no single character and left out.
    """
    forms = (form for char in chars for form in (char, char.lower(), char.upper()))
    return frozenset(form for form in forms if len(form) == 1)


def decompose_into_runs(
    chars: Iterable[str], min_length: int = 3
) -> tuple[list[tuple[str, str]], list[str]]:
    """Split a set into runs of consecutive characters and the characters left over.

    Returns the runs as inclusive ``(low, high)`` pairs. A run shorter than ``min_length`` counts
    as left over.
    """
    runs: list[tuple[str, str]] = []
    rest: list[str] = []
    # Within a run, a character's code point and its position rise together.
    numbered = enumerate(sorted(set(chars)))
    for _, group in groupby(numbered, key=lambda pair: ord(pair[1]) - pair[0]):
        run = [char for _, char in group]
        if len(run) >= min_length:
            runs.append((run[0], run[-1]))
        else:
            rest += run
    return runs, rest
