#!/usr/bin/env -S uv run pytest
"""The native .gram dialect: text in, grammar out."""

import pytest

from tablewright import GrammarError
from tablewright.gramparse import parse_gram
from tablewright.symbols import CharSet, describe


def rules_of(source: str) -> dict[str, list[str]]:
    """Spell every production of a grammar."""
    return {name: list(map(describe, bodies)) for name, bodies in parse_gram(source).rules.items()}


def only_symbol(body: str):
    """Return the symbol that a rule body of one symbol consists of."""
    [[symbol]] = parse_gram(f"St -> {body}\n").rules["St"]
    return symbol


@pytest.mark.parametrize(
    "definition",
    ["tok = {a, b, c}", "tok : {a, b, c}", "tok = a, b, c", "tok : a, b, c", "tok={a,b,c,}"],
)
def test_set_spellings(definition):
    grammar = parse_gram(f"{definition}\nSt -> tok\n")
    assert grammar.terminals == {"tok": CharSet(frozenset("abc"))}


def test_negative_set():
    grammar = parse_gram("tok : sigma - x, y\nSt -> tok\n")
    assert grammar.terminals == {"tok": CharSet(frozenset("xy"), negated=True)}


@pytest.mark.parametrize(
    ("spelling", "chars", "negated"),
    [
        ("[[x]]", "x", False),
        ("[[a-f]]", "abcdef", False),
        ("[[abcg-i]]", "abcghi", False),
        ("[[a-cA-C]]", "abcABC", False),
        ("[[0-3_]]", "0123_", False),
        (r"[[a\-c]]", "a-c", False),
        ("[[-a]]", "-a", False),
        ("[[a-]]", "a-", False),
        (r"[[\x30-\x33]]", "0123", False),
        ("[[^abc]]", "abc", True),
        ("[[^a-c]]", "abc", True),
        (r"[[^\nabc\r\0]]", "\nabc\r\0", True),
        (r"[[\^ab]]", "^ab", False),
        ("[[a^b]]", "a^b", False),
    ],
)
def test_ranges(spelling, chars, negated):
    assert only_symbol(spelling) == CharSet(frozenset(chars), negated)


@pytest.mark.parametrize(
    ("spelling", "char"),
    [
        (r"\n", "\n"), (r"\t", "\t"), (r"\0", "\0"), (r"\a", "\a"), (r"\\", "\\"), (r"\,", ","),
        (r"\x41", "A"), (r"\x0a", "\n"), (r"\u{41}", "A"), (r"\u{20AC}", "€"),
        (r"\u{1F600}", "😀"), ("é", "é"), (r"\@", "@"), (r"\#", "#"),
        (r"\x", "x"),  # an incomplete hex escape is a plain one
    ],
)  # fmt: skip
def test_escapes_mean_the_same_everywhere(spelling, char):
    in_a_set = parse_gram(f"tok = {{{spelling}}}\nSt -> tok\n").terminals["tok"]
    assert str(only_symbol(spelling)) == char
    assert str(only_symbol(f"({spelling})")) == char
    assert only_symbol(f"[[{spelling}]]") == in_a_set == CharSet(frozenset(char))
    assert rules_of(f'St -> "a{spelling}b"\n') == {"St": [f"a {char} b"]}


def test_an_escaped_quote_does_not_end_a_string():
    assert rules_of('St -> "a\\"b"\n') == {"St": ['a " b']}


@pytest.mark.parametrize(
    "body", ["<Bb>", "a | b", '"ab"', "tok", "epsilon", "[[a-c]]", "tok, a", "tok, [act]"]
)
def test_a_colon_introduces_a_rule_if_the_body_cannot_be_a_set(body):
    rest = "\ntok = {x, y}\nBb -> z\n"
    assert parse_gram(f"St : {body}{rest}") == parse_gram(f"St -> {body}{rest}")


def test_a_colon_before_plain_characters_introduces_a_set():
    assert parse_gram("St -> foo\nfoo : a, b\n").terminals == {"foo": CharSet(frozenset("ab"))}


@pytest.mark.parametrize(
    ("body", "expected", "helpers"),
    [
        ("a+", "a a_anon", {"a_anon": ["a a_anon", "epsilon"]}),
        ("a*", "a_anon", {"a_anon": ["a a_anon", "epsilon"]}),
        ("a +", "a a_anon", {"a_anon": ["a a_anon", "epsilon"]}),
        ("a*, a+", "a_anon a a_anon", {"a_anon": ["a a_anon", "epsilon"]}),
        ("tok+", "tok tok_anon", {"tok_anon": ["tok tok_anon", "epsilon"]}),
        ("_*", "group_anon", {"group_anon": ["_ group_anon", "epsilon"]}),
        ("<Bb>*", "Bb_anon", {"Bb_anon": ["Bb Bb_anon", "epsilon"]}),
        ('"ab"+', "a b ab_anon", {"ab_anon": ["a b ab_anon", "epsilon"]}),
        ("[[ab]]*", "set_anon", {"set_anon": ["{ab} set_anon", "epsilon"]}),
        ("(<Bb> x)", "Bb x", {}),
        ("(<Bb>, x)", "Bb x", {}),
        ("(a, b)+, c", "a b a_b_anon c", {"a_b_anon": ["a b a_b_anon", "epsilon"]}),
        ("(a [act])+", "a act a_act_anon", {"a_act_anon": ["a act a_act_anon", "epsilon"]}),
        ("(a b c)*", "a_b_seq_anon", {"a_b_seq_anon": ["a b c a_b_seq_anon", "epsilon"]}),
        (r"(\(, \*)+", "( * x28_x2A_anon", {"x28_x2A_anon": ["( * x28_x2A_anon", "epsilon"]}),
        (
            "((a)*)+",
            "a_anon a_anon_anon",
            {"a_anon": ["a a_anon", "epsilon"], "a_anon_anon": ["a_anon a_anon_anon", "epsilon"]},
        ),
        ("a, (epsilon)*, x", "a x", {}),
        # Between commas these are plain characters, not operators.
        ("(, a, ), *, +", "( a ) * +", {}),
    ],
)
def test_groupings_and_repetition_become_rules(body, expected, helpers):
    rules = rules_of(f"tok = {{0, 1}}\nSt -> {body}\nBb -> y\n")
    assert rules == {"St": [expected], "Bb": ["y"], **helpers}


def test_a_repetition_helper_does_not_take_an_existing_name():
    rules = rules_of("St -> a+\na_anon -> z\n")
    assert rules["St"] == ["a a_anon2"]
    assert rules["a_anon"] == ["z"]


def test_comments_labels_and_trailing_commas():
    source = "# a comment\nSt -> name: a, b, | c # another\n"
    assert rules_of(source) == {"St": ["a b", "c"]}


@pytest.mark.parametrize(
    ("source", "message"),
    [
        ("tok={a,b}\nSt->tok <St>\n", r"syntax error in bad.gram:2:9\n.*\n +\^\nunexpected '<'"),
        ("St->a b\n", r"unexpected end of input .*\nexpected one of: '->' or ':'"),
        ("= a\n", "expected one of: a name"),
        ("St -> [[z-a]]\n", "reversed"),
        ("St -> [[^]]\n", "is empty"),
        (r"St -> \u{110000}" + "\n", "beyond the last code point"),
        ("St -> <nope>, nope2\n", r"Unknown nonterminal\(s\): nope"),
        ("St -> nope\n", r"Unknown terminal\(s\): nope"),
        ("St -> [Aa], <Aa>\nAa -> b\n", "used as a rule and as an action: Aa"),
        ("tok = {a}\n", "defines no rules"),
        ("", "defines no rules"),
    ],
)
def test_mistakes_are_explained(source, message):
    with pytest.raises(GrammarError, match=message) as error:
        parse_gram(source, "bad.gram")
    assert "__ANON" not in str(error.value)
    assert "-1" not in str(error.value)
