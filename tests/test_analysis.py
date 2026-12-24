#!/usr/bin/env -S uv run pytest
"""Parse tables, conflicts, and the reports about them."""

import json
from textwrap import dedent

import pytest

from tablewright import GrammarError, Options
from tablewright.analysis import build_parse_table
from tablewright.gramparse import parse_gram
from tablewright.pipeline import compile_grammar
from tablewright.report import (
    analyze,
    debug_document,
    explain,
    format_grammar,
    format_health,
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


def test_analysis_of_a_healthy_grammar():
    # The set in brackets has no name, so it cannot be an unused one.
    health = analyze(parse_gram("St -> [[a-c]], <Opt>\nOpt -> x | epsilon\n"))
    assert format_health(health) == dedent("""\
        Grammar analysis:
          size: 2 nonterminals, 3 productions, 0 named terminals, 0 actions
          nullable nonterminals (1): Opt
          no issues detected""")


def test_analysis_finds_what_looks_like_a_mistake():
    source = """
    used = {a}
    forgotten = {b}
    St -> used, [act] | x, <Loop> | used, [act]
    Loop -> y, <Loop>
    Lost -> z
    """
    assert format_health(analyze(parse_gram(dedent(source)))) == dedent("""\
        Grammar analysis:
          size: 3 nonterminals, 5 productions, 2 named terminals, 1 actions
          nullable nonterminals (0): none
          WARNING: unreachable nonterminals (1): Lost
          WARNING: unproductive nonterminals (1): Loop
          WARNING: unused declared terminals (1): forgotten
          WARNING: duplicate production in St: used act""")


def test_a_grammar_is_listed_with_its_alternatives():
    grammar = parse_gram("St -> x, [act], <Opt>\nOpt -> y | epsilon\n")
    assert format_grammar(grammar) == dedent("""\
        St ->
              x [act] <Opt>
        Opt ->
              y
            | epsilon""")


EXPLAINED = "St -> x, <Opt>\nOpt -> y | epsilon\nLost -> [act]\n"


def test_explaining_a_nonterminal():
    compiled = compile_grammar(parse_gram(EXPLAINED))
    assert explain("Opt", compiled) == dedent("""\
        Explanation of nonterminal 'Opt':

          Productions:
            Opt -> y
            Opt -> epsilon

          Lookaheads:
            FIRST(Opt)  = { y, epsilon }
            FOLLOW(Opt) = { <end> }

          Parse-table row (lookahead -> production):
            on <end>                    -> epsilon
            on y                        -> y

          Emitted rules:
            static constexpr auto rule(Opt, y) -> ctll::push<ctll::anything>;
            static constexpr auto rule(Opt, ctll::epsilon) -> ctll::epsilon;""")
    assert explain("Nope", compiled) == "No nonterminal named 'Nope'. Available: Lost, Opt, St"

    unused = explain("Lost", compiled)
    assert "FOLLOW(Lost) = { (empty) }" in unused
    assert unused.count("this nonterminal is never selected") == 2


def test_the_debug_document_is_plain_data():
    grammar, options = parse_gram(EXPLAINED), Options(grammar_name="demo", optimization=1)
    document = debug_document(compile_grammar(grammar, options), analyze(grammar), options)
    assert json.loads(json.dumps(document)) == document
    assert document["options"] == {"optimization": 1, "q_grammar": True, "grammar_name": "demo"}
    assert document["grammar"]["Opt"] == ["y", "epsilon"]
    assert document["first"]["Opt"] == ["y", "epsilon"]
    assert document["follow"]["Opt"] == ["<end>"]
    assert document["parse_table"]["Opt"] == {"y": "y", "<end>": "epsilon"}
    assert document["terminal_aliases"] == {"x": "ctll::term<'x'>", "y": "ctll::term<'y'>"}
    assert document["analysis"]["unreachable"] == ["Lost"]
