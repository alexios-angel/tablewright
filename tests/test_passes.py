#!/usr/bin/env -S uv run pytest
"""The rewrites between parsing and analysis: a grammar in, a grammar out."""

from textwrap import dedent

import pytest

from tablewright import GrammarError
from tablewright.gramparse import parse_gram
from tablewright.transforms import (
    eliminate_left_recursion,
    left_factor,
)

REWRITES = {
    "left recursion": (
        eliminate_left_recursion,
        r"Sum -> <Sum>, \+, n | <Sum>, -, n | n",
        r"""
        Sum -> n, <Sum_tail>
        Sum_tail -> \+, n, <Sum_tail> | -, n, <Sum_tail> | epsilon
        """,
    ),
    "left recursion through another rule, which nothing needs afterwards": (
        eliminate_left_recursion,
        """
        St -> <Aa>, x | y
        Aa -> <St>, a | b
        """,
        """
        St -> b, x, <St_tail> | y, <St_tail>
        St_tail -> a, x, <St_tail> | epsilon
        """,
    ),
    "left recursion in two rules of which only one needs the other": (
        eliminate_left_recursion,
        """
        St -> <St>, x | <Aa>
        Aa -> <Aa>, y | z
        """,
        """
        St -> <Aa>, <St_tail>
        Aa -> z, <Aa_tail>
        Aa_tail -> y, <Aa_tail> | epsilon
        St_tail -> x, <St_tail> | epsilon
        """,
    ),
    "left recursion in rules that only an unused rule needs": (
        eliminate_left_recursion,
        """
        St -> x
        Lost -> <Aa>
        Aa -> <Aa>, y | z
        """,
        """
        St -> x
        Lost -> <Aa>
        Aa -> z, <Aa_tail>
        Aa_tail -> y, <Aa_tail> | epsilon
        """,
    ),
    "right recursion": (eliminate_left_recursion, "St -> a, <St> | b", "St -> a, <St> | b"),
    "a shared beginning": (
        left_factor,
        "St -> a, b | c | a, d | a",
        """
        St_a -> epsilon | b | d
        St -> a, <St_a> | c
        """,
    ),
    "a shared beginning after actions": (
        left_factor,
        "St -> [aa], x, y | [aa], x, z | [bb], x",
        """
        St_aa -> y | z
        St -> [aa], x, <St_aa> | [bb], x
        """,
    ),
}


@pytest.mark.parametrize(("rewrite", "before", "after"), REWRITES.values(), ids=REWRITES)
def test_rewrite(rewrite, before, after):
    rules, expected = (parse_gram(dedent(text) + "\n").rules for text in (before, after))
    assert list(rewrite(parse_gram(dedent(before) + "\n")).rules.items()) == list(expected.items())
    assert rules == parse_gram(dedent(before) + "\n").rules, "a pass must not change its input"


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("St -> <St>, x\n", "every alternative of 'St' begins with 'St' again"),
        ("St -> <St>\n", "so it can never match"),
        ("St -> [act], <St>, x | y\n", "cannot be eliminated in: St"),
        ("St -> <Aa>, <St>, x | y\nAa -> a | epsilon\n", "cannot be eliminated in: St"),
        ("St -> <Aa>*\nAa -> a | epsilon\n", r"in: Aa_anon.*X has to match something"),
    ],
)
def test_left_recursion_that_cannot_be_rewritten_is_refused(source, message):
    with pytest.raises(GrammarError, match=message):
        eliminate_left_recursion(parse_gram(source))
