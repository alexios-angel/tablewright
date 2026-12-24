#!/usr/bin/env -S uv run pytest
"""Grammars in other languages, translated to EDS."""

import logging
from textwrap import dedent

import pytest

from tablewright import GrammarError, RegexSyntaxError, convert_to_eds, generate
from tablewright.frontends import FRONTENDS
from tests.ctll import Machine

TRANSLATIONS = {
    "ebnf: operators": (
        "ebnf",
        """
        (* ISO 14977, with the usual variants *)
        start = 'a', ["b"], {"c"}, 2 * "d" ;
        tw_optional_1 ::= "x" .
        """,
        """
        start -> a, <tw_optional_2>, <tw_group_4>*, <tw_group_5>
        tw_optional_1 -> x
        tw_group_3 -> b
        tw_optional_2 -> <tw_group_3> | epsilon
        tw_group_4 -> c
        tw_group_5 -> d, d
        """,
    ),
    "ebnf: exceptions and actions": (
        "ebnf",
        'start = char - "b", ?push_pair?, ("x" | epsilon)+;\nchar = "a" | "b" | "c";',
        """
        start -> [[ac]], [push_pair], <tw_group_1>+
        char -> a | b | c
        tw_group_1 -> x | epsilon
        """,
    ),
    "w3c: classes, references and comments": (
        "w3c",
        r"""
        /* the notation of the XML specification */
        S     ::= [#x20#x9#xD#xA]+
        Name  ::= [A-Z_a-z] Rest* (* one *)
        Rest  ::= [-.0-9] | #xB7 | Any - '-'
        Any   ::= [a-c-]
        Value ::= '"' [^"\]* '"' ?done? "<?xml"?
        """,
        r"""
        tw_S -> [[\t\n\r\x20]]+
        Name -> [[A-Z_a-z]], <Rest>*
        Rest -> [[\-.0-9]] | \u{b7} | [[a-c]]
        Any -> [[\-a-c]]
        Value -> \", [[^"\\]]*, \", [done], <tw_optional_1>
        tw_optional_1 -> "<?xml" | epsilon
        """,
    ),
    "lark: terminals": (
        "lark",
        r"""
        start: INT WORD KEYWORD SIGN OTHER ARROW
        DIGIT: /[0-9]/
        INT: DIGIT+
        WORD: /[a-z]+(-[a-z]+)?/
        KEYWORD: "if"i
        SIGN: "+" | "-"
        OTHER: /[^"\\]/
        ARROW: "->"
        """,
        r"""
        DIGIT = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9}
        SIGN = {\+, -}
        OTHER = sigma - {\", \\}
        start -> <INT>, <WORD>, <KEYWORD>, SIGN, OTHER, <ARROW>
        INT -> DIGIT+
        WORD -> <tw_group_1>
        KEYWORD -> [[Ii]], [[Ff]]
        ARROW -> "->"
        tw_optional_2 -> -, [[a-z]]+ | epsilon
        tw_group_1 -> [[a-z]]+, <tw_optional_2>
        """,
    ),
    "lark: terminals that are more than one character out of a set": (
        "lark",
        """
        start: ANY EITHER WORDS SELF
        ANY: /[^a]/ | "a"
        EITHER: "xy" | "z"
        WORDS: "if"i+
        SELF: MUTUAL
        MUTUAL: SELF
        """,
        """
        start -> <ANY>, <EITHER>, <WORDS>, <SELF>
        ANY -> [[^a]] | a
        EITHER -> "xy" | z
        WORDS -> <tw_repeat_1>+
        SELF -> <MUTUAL>
        MUTUAL -> <SELF>
        tw_repeat_1 -> [[Ii]], [[Ff]]
        """,
    ),
    "lark: rules": (
        "lark",
        """
        %override x.2: "a".."c" @act -> alias
            | ("b" ["c"])* "d" ~ 1..3 "e" ~ 2  // which leaves two of the d's optional
        !other: "z"
        ?start: x other? # the first rule, wherever it is
        """,
        """
        start -> <tw_x>, <tw_optional_1>
        tw_x -> [[a-c]], [act] | <tw_group_2>*, <tw_group_4>, <tw_group_7>
        tw_other -> z
        tw_optional_1 -> <tw_other> | epsilon
        tw_optional_3 -> c | epsilon
        tw_group_2 -> b, <tw_optional_3>
        tw_optional_6 -> d | epsilon
        tw_optional_5 -> d, <tw_optional_6> | epsilon
        tw_group_4 -> d, <tw_optional_5>
        tw_group_7 -> e, e
        """,
    ),
}


@pytest.mark.parametrize(("language", "source", "eds"), TRANSLATIONS.values(), ids=TRANSLATIONS)
def test_translation(language, source, eds):
    assert convert_to_eds(dedent(source), language).splitlines() == dedent(eds).strip().splitlines()


@pytest.mark.parametrize(
    ("language", "source"),
    [
        ("eds", 'St -> x, [act], <Aa>, "yz"\nAa -> [[ab]], <Aa> | epsilon\n'),
        ("ebnf", 'St = "x", ?act?, Aa, "yz";\nAa = ("a" | "b"), Aa | epsilon;'),
        ("w3c", "St ::= 'x' ?act? Aa 'yz'\nAa ::= [ab] Aa | epsilon"),
        ("lark", 'start: "x" @act aa "yz"\naa: /[ab]/ aa |\n'),
    ],
)
def test_every_language_describes_the_same_parser(language, source):
    machine = Machine(generate(source, language=language))
    assert machine.run("xabbayz") == [("act", 1)]
    assert machine.run("xyz") == [("act", 1)]
    assert machine.run("xabby") is None


@pytest.mark.parametrize(
    ("language", "source", "message"),
    [
        ("ebnf", 'start = foo - "b";\nfoo = "a", "x";', "only translatable"),
        ("ebnf", 'start = "a" - "bc";', "only translatable"),
        ("ebnf", 'start = "a" - "a";', "removes every character"),
        ("ebnf", "start = , ;", r"<grammar>:1:9\n.*\n +\^\nunexpected ','"),
        ("ebnf", "start = b;", "undefined names: b"),
        ("ebnf", 'start = "a", ?epsilon?;', "not usable"),
        ("ebnf", 'start = "a"', r"<grammar>\nunexpected end of input .*\nexpected one of: '\('"),
        ("w3c", "Doc ::= []", "syntax error"),
        ("w3c", "Doc ::= [z-a]", "reversed"),
        ("lark", "start: missing\n", "undefined names: missing"),
        ("lark", "start: TOKEN\nTOKEN: MISSING\n", "undefined names: MISSING"),
        ("lark", "%declare EXT\nstart: EXT\n", "declaring a token is not enough"),
        ("lark", "%import common.WORD\nstart: WORD\n", "undefined names: WORD"),
        ("lark", 'start: "a" @x\n', "two or more characters"),
        ("lark", "start: @act2*\n", "syntax error"),
        ("lark", 'start: "a" ~ 3..1\n', "0 <= min <= max"),
        ("lark", 'start{x}: x "a"\n', "templates"),
        ("lark", 'start: "ab".."c"\n', "single-character endpoints"),
        ("lark", 'start: "a".."bc"\n', "single-character endpoints"),
        ("lark", 'TOKEN: "a"\n', "no parser rules"),
    ],
)
def test_what_cannot_be_translated_is_explained(language, source, message):
    with pytest.raises(GrammarError, match=message):
        convert_to_eds(source, language)


def test_a_bad_regex_in_a_terminal_is_reported_as_such():
    with pytest.raises(RegexSyntaxError, match="anchor"):
        convert_to_eds("start: BAD\nBAD: /^a/\n", "lark")


@pytest.mark.parametrize(
    ("language", "source", "warning"),
    [
        (
            "lark",
            '%import common.WS\n%ignore WS\nstart: "a"\n',
            "%ignore is parsed but not applied",
        ),
    ],
)
def test_what_is_dropped_is_mentioned(language, source, warning, caplog):
    with caplog.at_level(logging.WARNING):
        convert_to_eds(source, language)
    assert warning in caplog.text


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError, match="unknown grammar language 'yacc'; use eds, ebnf"):
        convert_to_eds("", "yacc")


def test_a_frontend_only_has_to_be_listed(monkeypatch):
    monkeypatch.setitem(FRONTENDS, "words", lambda source, filename: f'St -> "{source.strip()}"')
    assert Machine(generate("hello\n", language="words")).run("hello") == []
