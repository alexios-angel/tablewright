#!/usr/bin/env -S uv run pytest
"""Grammars in other languages, translated to EDS."""

from textwrap import dedent

import pytest

from tablewright import GrammarError, convert_to_eds, generate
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
    ],
)
def test_what_cannot_be_translated_is_explained(language, source, message):
    with pytest.raises(GrammarError, match=message):
        convert_to_eds(source, language)


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError, match="unknown grammar language 'yacc'; use eds, ebnf"):
        convert_to_eds("", "yacc")


def test_a_frontend_only_has_to_be_listed(monkeypatch):
    monkeypatch.setitem(FRONTENDS, "words", lambda source, filename: f'St -> "{source.strip()}"')
    assert Machine(generate("hello\n", language="words")).run("hello") == []
