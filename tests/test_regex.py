#!/usr/bin/env -S uv run pytest
"""The regular expressions of Lark terminals."""

import re
from itertools import product

import pytest

from tablewright import RegexSyntaxError, generate, parse_regex
from tablewright.frontends.nodes import ANY_CHAR, Alt, Repeat, Seq, UpTo
from tablewright.symbols import CharSet
from tests.ctll import Machine


def chars(text: str, negated: bool = False) -> CharSet:
    return CharSet(frozenset(text), negated)


A, B = chars("a"), chars("b")


@pytest.mark.parametrize(
    ("pattern", "flags", "expected"),
    [
        ("ab", "", Seq((A, B))),
        ("a|b", "", Alt((A, B))),
        ("a+", "", Repeat(A, "+")),
        ("a*?", "", Repeat(A, "*")),
        ("a?", "", UpTo(1, A)),
        ("a{3}", "", Seq((A, A, A))),
        ("a{2,}", "", Seq((A, A, Repeat(A, "*")))),
        ("a{1,3}?", "", Seq((A, UpTo(2, A)))),
        ("a{x", "", Seq((A, chars("{"), chars("x")))),
        ("a]}", "", Seq((A, chars("]"), chars("}")))),
        (".", "", chars("\n", negated=True)),
        (".", "s", ANY_CHAR),
        ("[a-c_]", "", chars("abc_")),
        (r"[^\"\\]", "", chars('"\\', negated=True)),
        ("[]a]", "", chars("]a")),
        ("[^]]", "", chars("]", negated=True)),
        ("[-a]", "", chars("-a")),
        ("[a-]", "", chars("a-")),
        (r"[\d_]", "", chars("0123456789_")),
        (r"[\b]", "", chars("\b")),
        (r"\D", "", chars("0123456789", negated=True)),
        (r"\x41\u0042\n\.", "", Seq((chars("A"), chars("B"), chars("\n"), chars(".")))),
        ("a", "i", chars("aA")),
        ("[a-b]", "i", chars("abAB")),
        ("ß", "i", chars("ß")),  # its uppercase form is two characters
        ("a b # comment\n [ ]", "x", Seq((A, B, chars(" ")))),
    ],
)
def test_parse(pattern, flags, expected):
    assert parse_regex(pattern, flags) == expected


@pytest.mark.parametrize("pattern", ["(ab)", "(?:ab)", "(?P<name>ab)", "(?#note)ab", "a()b"])
def test_groups_add_nothing(pattern):
    assert parse_regex(pattern) == Seq((A, B))


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        ("^a", "anchor"),
        ("a$", "anchor"),
        (r"a\b", "anchor"),
        (r"[\A]", "anchor"),
        (r"(a)\1", "backreferences"),
        (r"(a)(b)\12", "backreferences"),
        ("(?P<n>a)(?P=n)", "backreferences"),
        ("(?=a)b", "lookarounds"),
        ("(?<!a)b", "lookarounds"),
        ("(?i:a)", "inline flags"),
        ("a*+", "possessive"),
        ("a{3,1}", "max is below min"),
        ("a{513}", "explode"),
        ("a{0,513}", "explode"),
        (r"[a\D]", "negated shorthand"),
        (r"[\d-z]", "cannot bound a range"),
        (r"[a-\d]", "cannot bound a range"),
        ("[z-a]", "reversed"),
        (r"a\x4", "exactly 2 hex digits"),
        (r"\N{DASH}", "named escapes"),
        (r"\U00110000", "beyond the last code point"),
        ("a**", "cannot parse"),
        ("a)", "cannot parse"),
        ("(a", "incomplete"),
        ("[a", "incomplete"),
        ("[]", "incomplete"),
        ("a\\", "cannot parse"),
    ],
)
def test_what_no_grammar_can_express_is_refused(pattern, message):
    with pytest.raises(RegexSyntaxError, match=message) as error:
        parse_regex(pattern)
    assert f"/{pattern}/" in str(error.value)


@pytest.mark.parametrize(
    ("pattern", "position"),
    [("ab^", 2), (r"a\x4", 1), ("ab[c-a]", 3), ("a)b", 1), ("(ab", 3), ("[]", 2)],
)
def test_an_error_points_at_the_problem(pattern, position):
    with pytest.raises(RegexSyntaxError) as error:
        parse_regex(pattern)
    assert error.value.position == position
    assert str(error.value).endswith(f"/{pattern}/\n   {' ' * position}^")


@pytest.mark.parametrize("flags", ["q", "l"])
def test_flags_without_a_meaning_are_refused(flags):
    with pytest.raises(RegexSyntaxError, match="flag"):
        parse_regex("a", flags)


@pytest.mark.parametrize(
    "pattern",
    [
        "a", "a|bc|", "(ab|ba)+", "a?b?c", "a*b+", "[ab]*c", "[^a]b", ".b.", "a{2}", "a{1,3}b",
        "a{2,}b?", "(a(b|c)?)*", "(?:a|b){2,3}c", "((a|b)c){0,2}", "[a-b]{0,4}",
    ],
)  # fmt: skip
def test_the_generated_parser_agrees_with_re(pattern):
    machine = Machine(generate(f"start: /{pattern}/\n", language="lark"))
    texts = ["".join(text) for length in range(6) for text in product("abc", repeat=length)]
    accepted = [text for text in texts if machine.run(text) is not None]
    assert accepted == [text for text in texts if re.fullmatch(pattern, text)]


def test_the_largest_repetition_does_not_exhaust_the_stack():
    machine = Machine(generate("start: /a{0,512}/\n", language="lark"))
    assert machine.run("a" * 512) == []
    assert machine.run("a" * 513) is None
