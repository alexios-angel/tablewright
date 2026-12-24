#!/usr/bin/env -S uv run pytest
"""The algebra of character sets."""

from itertools import product

from tablewright.symbols import CharSet

SETS = [
    CharSet(frozenset(chars), negated)
    for chars in ("", "a", "ab", "bc")
    for negated in (False, True)
]


def members(charset: CharSet) -> set[str]:
    """Return which of a few characters a set has. Every set here treats z as any other one."""
    return {char for char in "abcz" if (char in charset.chars) != charset.negated}


def test_character_sets_behave_like_sets():
    for one, other in product(SETS, SETS):
        assert members(one & other) == members(one) & members(other)
        assert members(one | other) == members(one) | members(other)
        assert members(one - other) == members(one) - members(other)
    for charset in SETS:
        assert members(~charset) == set("abcz") - members(charset)
        assert bool(charset) == bool(members(charset))
