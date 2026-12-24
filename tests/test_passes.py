#!/usr/bin/env -S uv run pytest
"""The rewrites between parsing and analysis: a grammar in, a grammar out."""

from dataclasses import replace
from textwrap import dedent

import pytest

from tablewright import GrammarError, Options
from tablewright.gramparse import parse_gram
from tablewright.optimize import merge_identical_rules, optimize
from tablewright.pipeline import compile_grammar
from tablewright.symbols import CharSet
from tablewright.transforms import (
    eliminate_left_recursion,
    inline_character_classes,
    left_factor,
    resolve_other,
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
    "a character class": (
        inline_character_classes,
        """
        St -> <digit>, <St> | x, <dot>
        digit -> 0 | 1
        dot -> .
        """,
        "St -> 0, <St> | 1, <St> | x, .",
    ),
    "an optional character class with nothing but an action after it": (
        inline_character_classes,
        """
        St -> <sign>, [act]
        sign -> - | epsilon
        """,
        "St -> -, [act] | [act]",
    ),
    "a character class that has to stay": (
        inline_character_classes,
        """
        St -> <sign>, x
        sign -> \\+ | epsilon
        """,
        """
        St -> <sign>, x
        sign -> \\+ | epsilon
        """,
    ),
    "identical rules": (
        merge_identical_rules,
        """
        St -> <Aa>, <Bb>, <Cc>
        Aa -> x, <Aa> | y
        Bb -> x, <Bb> | y
        Cc -> y, <Dd>
        Dd -> <Aa>, <Bb>, <Cc>
        """,
        """
        St -> <Aa>, <Aa>, <Cc>
        Aa -> x, <Aa> | y
        Cc -> y, <St>
        """,
    ),
    "a rule used once": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, <Bb>, <Bb>
        Aa -> [[^y]] | y, y
        Bb -> z, z
        """,
        """
        St -> [[^y]], <Bb>, <Bb> | y, y, <Bb>, <Bb>
        Bb -> z, z
        """,
    ),
    "an optional rule used once": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, b
        Aa -> [[^b]] | epsilon
        """,
        "St -> [[^b]], b | b",
    ),
    "an optional rule used once, before a negative set": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, [[^b]]
        Aa -> a | epsilon
        """,
        "St -> a, [[^b]] | [[^b]]",
    ),
    "a rule used once, where inlining it would undo the factoring": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> x, <Aa>
        Aa -> y | z
        """,
        """
        St -> x, <Aa>
        Aa -> y | z
        """,
    ),
    "a rule used once, where what follows it would take its characters": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, a
        Aa -> [[^b]] | epsilon
        """,
        """
        St -> <Aa>, a
        Aa -> [[^b]] | epsilon
        """,
    ),
    "an optional rule used once, whose own characters may also follow it": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, a
        Aa -> [act], <Bb>
        Bb -> a | epsilon
        """,
        """
        St -> [act], <Bb>, a
        Bb -> a | epsilon
        """,
    ),
    "the same with negative sets": (
        lambda grammar: optimize(grammar, 2),
        """
        St -> <Aa>, [[^a]]
        Aa -> [act], <Bb>
        Bb -> [[^b]] | epsilon
        """,
        """
        St -> [act], <Bb>, [[^a]]
        Bb -> [[^b]] | epsilon
        """,
    ),
    "a rule that nothing uses": (
        lambda grammar: optimize(grammar, 3),
        """
        St -> x
        Lost -> y
        """,
        """
        St -> x
        Lost -> y
        """,
    ),
    "a rule with one production": (
        lambda grammar: optimize(grammar, 3),
        """
        St -> <Bb>, <Bb>
        Bb -> z, z
        """,
        "St -> z, z, z, z",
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


def test_other_is_what_the_neighbouring_alternatives_leave():
    grammar = parse_gram("St -> a | [act], other | <Bb>, c\nBb -> [[bd]] | epsilon\n")
    assert resolve_other(grammar).terminals == {"other": CharSet(frozenset("abcd"), negated=True)}


def test_other_cannot_be_worked_out_next_to_a_negative_set():
    with pytest.raises(GrammarError, match="'St' has a negative set next to 'other'"):
        resolve_other(parse_gram("St -> [[^a]], x | other, y\n"))


def test_other_is_only_defined_where_it_is_used():
    grammar = parse_gram("St -> a\n")
    assert resolve_other(grammar) is grammar


def test_merging_keeps_the_start_rule():
    grammar = replace(parse_gram("Aa -> x, <Aa> | y\nSt -> x, <St> | y\n"), start="St")
    assert list(merge_identical_rules(grammar).rules) == ["St"]


def test_each_level_makes_the_parser_smaller():
    source = """
    St -> <Once>, <Twice>, <Twice>, <Alike>, <Same>
    Once -> a, b | b
    Twice -> c, d
    Alike -> x, <Alike> | y
    Same -> x, <Same> | y
    """
    rules = [
        list(compile_grammar(parse_gram(source), Options(optimization=level)).grammar.rules)
        for level in range(4)
    ]
    assert rules == [
        ["St", "Once", "Twice", "Alike", "Same"],
        ["St", "Once", "Twice", "Alike"],
        ["St", "Twice", "Alike"],
        ["St", "Alike"],
    ]
