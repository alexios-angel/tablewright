#!/usr/bin/env -S uv run pytest
"""Parse tables, conflicts, and the reports about them."""

from textwrap import dedent

import pytest

from tablewright import GrammarError
from tablewright.analysis import build_parse_table
from tablewright.gramparse import parse_gram
from tablewright.report import (
    format_grammar,
    format_table,
)


def test_first_follow_and_the_parse_table():
    source = (
        "tok = {x, y}\nSt -> <Opt>, tok | [act], <End>\nOpt -> a | epsilon\nEnd -> b | epsilon\n"
    )
    assert format_table(build_parse_table(parse_gram(source))) == dedent("""\
        FIRST sets:
          End = { b, epsilon }
          Opt = { a, epsilon }
          St  = { a, b, tok, epsilon }

        FOLLOW sets:
          End = { <end> }
          Opt = { tok }
          St  = { <end> }

        Parse table:
          End:
              on <end>                    -> epsilon
              on b                        -> b
          Opt:
              on a                        -> a
              on tok                      -> epsilon
          St:
              on <end>                    -> act End
              on a                        -> Opt tok
              on b                        -> act End
              on tok                      -> Opt tok""")


@pytest.mark.parametrize(
    ("source", "shared"),
    [
        # Factoring looks at the symbols as written, so it does not see this one.
        ("St -> <Aa> | <Bb>\nAa -> x, y\nBb -> x, z\n", "x"),
        ("St -> <Aa> | <Bb>\nAa -> a | epsilon\nBb -> b | epsilon\n", "<end>"),
        # Terminals with different names that share characters.
        ("St -> [[a-m]], x | [[k-z]], y\n", "{klm}"),
        ("St -> [[a-z]], x | b, y\n", "{b}"),
        ("St -> [[^a]], x | [[^b]], y\n", "sigma-{ab}"),
    ],
)
def test_two_productions_for_one_character_are_a_conflict(source, shared):
    for q_grammar in (True, False):
        with pytest.raises(GrammarError) as error:
            build_parse_table(parse_gram(source), q_grammar=q_grammar)
        assert f"conflict in nonterminal 'St' on lookahead '{shared}'" in str(error.value)


@pytest.mark.parametrize(
    ("source", "shared"),
    [
        ("St -> <Opt>, x\nOpt -> x | epsilon\n", "'Opt' on lookahead 'x'"),
        ("St -> <Opt>, [[xz]]\nOpt -> [[xy]] | epsilon\n", "'Opt' on lookahead '{x}'"),
        ("St -> [[^a]], x | b, y\n", "'St' on lookahead '{b}'"),
    ],
)
def test_only_a_q_grammar_ranks_its_productions(source, shared):
    build_parse_table(parse_gram(source))
    with pytest.raises(GrammarError, match=r"^Grammar is not LL\(1\)") as error:
        build_parse_table(parse_gram(source), q_grammar=False)
    assert shared in str(error.value)


def test_a_move_that_is_never_made_is_not_listed():
    table = build_parse_table(parse_gram("St -> <Opt>, x\nOpt -> [[xy]] | epsilon\n"))
    assert [move.chars for move in table.transitions["Opt"]] == [{"x", "y"}]


def test_a_grammar_is_listed_with_its_alternatives():
    grammar = parse_gram("St -> x, [act], <Opt>\nOpt -> y | epsilon\n")
    assert format_grammar(grammar) == dedent("""\
        St ->
              x [act] <Opt>
        Opt ->
              y
            | epsilon""")
