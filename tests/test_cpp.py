#!/usr/bin/env -S uv run pytest
"""The generated C++: its layout, the names in it, and what a compiler makes of it."""

import shutil
import subprocess
from pathlib import Path
from string import printable

import pytest

from tablewright import Options, generate
from tablewright.chartools import decompose_into_runs
from tablewright.generators.cpp_ctll import char_literal
from tablewright.gramparse import parse_gram
from tablewright.pipeline import compile_grammar
from tests.ctll import Machine

HERE = Path(__file__).parent


def test_the_whole_header():
    grammar, header = HERE / "list.gram", HERE / "list.hpp"
    options = Options(namespace="demo", guard="LIST_HPP", grammar_name="list")
    assert generate(grammar.read_text(), options) == header.read_text()


@pytest.mark.parametrize(
    ("char", "literal"),
    [
        ("a", "'a'"), ("0", "'0'"), (" ", "' '"), ("(", r"'\x28'"), ("}", r"'\x7D'"),
        ("\\", r"'\\'"), ('"', r"'\"'"), ("'", r"'\''"), ("\n", r"'\x0A'"), ("\0", r"'\x00'"),
        ("\xff", r"U'\xFF'"), ("€", r"U'\x20AC'"), ("😀", r"U'\x1F600'"),
    ],
)  # fmt: skip
def test_character_literals(char, literal):
    assert char_literal(char) == literal


@pytest.mark.parametrize(
    ("source", "names"),
    [
        (r"St -> a, 0, \(, _, é, €, \x01", ["d0", "open", "underscore", "é", "x20ac", "x01", "a"]),
        ("word = {a, b}\nSt -> word", ["word"]),
        ("one = {a}\ntwo = {a}\nSt -> two", ["one"]),
        ("d0 = {x, y}\nSt -> 0, d0", ["d0", "d02"]),
        ("St -> ², ·", ["xb7", "xb2"]),
        ("uchar = sigma - {x}\nSt -> uchar", ["terminal_uchar"]),
        (r"St -> \(, <open>" + "\nopen -> x, y", ["open_", "y", "x"]),
        ('St -> [[^"]]', ["not_doublequote"]),
        ("St -> x, <Aa>\nAa -> a | other", ["_others", "x", "a"]),
        ("ab = {a, b}\nbits = {0, 1}\nSt -> [[01ab_]]", ["bits__underscore__ab"]),
        ("not_ab = sigma - {a, b}\ndash = {-}\nSt -> [[ab\\-]]", ["minus__a__b"]),
        ("St -> [[!#%&'*+,./:;<=>?@^`~]]", ["set_1"]),
    ],
)
def test_terminals_are_named_after_what_they_match(source, names):
    assert list(compile_grammar(parse_gram(source + "\n")).output.aliases) == names


def rules_for(source: str, **options) -> list[str]:
    """Return the ``lookahead -> pushed`` part of every rule of the start symbol."""
    output = compile_grammar(parse_gram(source), Options(**options)).output
    return [line.partition("(St, ")[2].rstrip(";") for line in output.rules["St"]]


def test_a_negative_set_is_narrowed_only_where_overloading_would_be_ambiguous():
    # ctll::term<'a'> is an exact match, so it wins without any help.
    assert rules_for("St -> a, x | [[^b]], y\n") == [
        "a) -> ctll::push<ctll::anything, x>",
        "not_b) -> ctll::push<ctll::anything, y>",
    ]
    assert rules_for("St -> [[ac]], x | [[^b]], y\n") == [
        "a__c) -> ctll::push<ctll::anything, x>",
        "not_a__b__c) -> ctll::push<ctll::anything, y>",
    ]


def test_two_names_for_one_set_are_one_move():
    source = "one = {a}\ntwo = {a}\nSt -> x, one | y, two\n"
    assert rules_for(source) == ["x__y) -> ctll::push<ctll::anything, one>"]


def test_range_lookaheads():
    source = "St -> [[0-9A-Z_]], x\n"
    assert len(rules_for(source)) == 1
    assert rules_for(source, range_lookaheads=True) == [
        "ctll::range<'0','9'>) -> ctll::push<ctll::anything, x>",
        "ctll::range<'A','Z'>) -> ctll::push<ctll::anything, x>",
        "ctll::term<'_'>) -> ctll::push<ctll::anything, x>",
    ]
    assert rules_for("St -> [[0-9A-Z_a]], x\n", range_lookaheads=True)[-1].startswith(
        "underscore__a"
    )
    small = "St -> [[0-9]], x\n"
    assert rules_for(small, range_lookaheads=True) == rules_for(small)


@pytest.mark.parametrize(
    ("chars", "runs", "rest"),
    [
        ("9876543210", [("0", "9")], []),
        ("abcXYZ_", [("X", "Z"), ("a", "c")], ["_"]),
        ("ab", [], ["a", "b"]),  # too short to be worth a range
        ("cims", [], ["c", "i", "m", "s"]),
        ("", [], []),
    ],
)
def test_runs_of_consecutive_characters(chars, runs, rest):
    assert decompose_into_runs(chars) == (runs, rest)


CTLL = """
#include <type_traits>
namespace ctll {
template <auto> struct term {};
template <typename...> struct push {};
struct epsilon {};
struct action {};
struct anything {};
template <auto Low, decltype(Low) High> struct range {
    template <auto V, typename = std::enable_if_t<(Low <= V && V <= High)>> range(term<V>);
};
template <auto... Set> struct set {
    template <auto V, typename = std::enable_if_t<((Set == V) || ...)>> set(term<V>);
};
template <auto... Set> struct neg_set {
    template <auto V, typename = std::enable_if_t<((Set != V) && ...)>> neg_set(term<V>);
};
}
"""
EVERYTHING = r"""
letter = {a, b, c, d, e, f, g, h, i, j, k, l, m, n, o, p, q, r, s, t, u, v, w, x, y, z}
namespace = {n}
start  -> <value>*, [end]
value  -> <word> | <text> | <list> | é, € | "->" | <class>, namespace
word   -> letter+, [push]
text   -> \", <inside>, \"
inside -> \\, [[nt\\"]], <inside> | \{, <list>, <inside> | other, <inside> | epsilon
list   -> \(, (<value>, \,)*, \)
class  -> [[!#$]] | [[^!-~\x00-\x20éx]]
"""


@pytest.mark.parametrize("compiler", ["clang++", "g++"])
@pytest.mark.parametrize("standard", ["c++17", "c++20"])
@pytest.mark.parametrize("optimization", [0, 3])
def test_a_compiler_selects_the_expected_rules(compiler, standard, optimization, tmp_path):
    """The header compiles without warnings, and ``Machine`` reads it as a compiler does."""
    if not shutil.which(compiler):
        pytest.skip(f"{compiler} is not installed")
    header = generate(
        EVERYTHING, Options(optimization=optimization, range_lookaheads=optimization == 3)
    )
    machine = Machine(header)
    checks = []
    for state in sorted(machine.states):
        for char in [*printable, "é", "€", "ü"]:
            pushed = machine.select(state, char)
            expected = f"ctll::push<{', '.join(pushed)}>" if pushed else "ctll::epsilon"
            checks.append(
                f"static_assert(std::is_same_v<decltype(rule({state}{{}}, "
                f"ctll::term<{char_literal(char)}>{{}})), "
                f"{'reject' if pushed is None else expected}>);"
            )

    (tmp_path / "ctll").mkdir()
    (tmp_path / "ctll/grammars.hpp").write_text(CTLL)
    (tmp_path / "g").mkdir()
    (tmp_path / "g/g.hpp").write_text(header)
    program = tmp_path / "check.cpp"
    program.write_text(
        '#include "g/g.hpp"\nstruct reject {};\n'
        "struct augmented: g::g { using g::g::rule; static constexpr auto rule(...) -> reject; };\n"
        "struct check: augmented {\n" + "\n".join(checks) + "\n};\n"
    )
    flags = [f"-std={standard}", "-pedantic", "-Wall", "-Wextra", "-Wconversion", "-Werror"]
    subprocess.run([compiler, *flags, "-fsyntax-only", program], check=True)
