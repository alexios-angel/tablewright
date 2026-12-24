#!/usr/bin/env -S uv run pytest
"""What the generated parsers accept, and which actions they run on the way.

Every grammar here goes through every optimization level: none may change the language.
"""

import pytest

from tablewright import Options, generate
from tests.ctll import Machine

LEVELS = [
    Options(optimization=0),
    Options(optimization=1),
    Options(optimization=2),
    Options(optimization=3),
    Options(optimization=3, range_lookaheads=True),
]

NESTED = "St -> (, <St>, ) | [, <St>, ] | epsilon\n"
JSON = r"""
digit = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9}
start    -> <value>
value    -> <text> | <number> | <array> | "true", [yes] | "null", [nil]
text     -> \", [text_start], [[^"\\]]*, \", [text_end]
number   -> digit+, [number_end]
array    -> \[, [array_start], <elements>, \], [array_end]
elements -> <value>, (\, <value>)* | epsilon
"""

# grammar: (accepted texts, rejected texts)
LANGUAGES = {
    "one rule": ("St -> a, b\n", ["ab"], ["", "a", "b", "abb"]),
    "alternatives": ("St -> a | b, c\n", ["a", "bc"], ["", "b", "ac"]),
    "recursion": (NESTED, ["", "()", "([()])"], ["(", "(]", "())"]),
    "several statements for one rule": ("St -> a\nSt -> b\n", ["a", "b"], ["", "ab"]),
    "@ is epsilon": ("St -> a, <St> | @\n", ["", "a", "aaa"], ["@", "a@"]),
    "strings": ('St -> "ab", "cd" | "x"\n', ["abcd", "x"], ["ab", "abdc", "abab"]),
    "named sets": (
        "vowel = {a, e}\nother_than_a = sigma - {a}\nSt -> vowel, other_than_a\n",
        ["ab", "ee", "e!"],
        ["aa", "ba", "e"],
    ),
    "ranges": ("St -> [[a-c_]], [[^a-c]]\n", ["ax", "__"], ["ab", "d_", "_"]),
    "a dash and a bracket in a range": (r"St -> [[\-\]a]]+" + "\n", ["-]a", "a"], ["", "\\"]),
    "repetition": ("St -> a*, b+, (c, d)*\n", ["b", "aabb", "bcdcd"], ["", "a", "bc", "bcdc"]),
    "nested repetition": ("St -> ((a, b)+, c)*\n", ["", "ababc", "abcabc"], ["ab", "c"]),
    "a repeated epsilon is nothing": ("St -> a, (epsilon)*, b\n", ["ab"], ["a", "aab"]),
    # A class is inlined, or it would compete with an alternative that spells out a member of it.
    "a class beside one of its members": (
        "St -> <special>, x | ., x\nspecial -> . | (\n",
        [".x", "(x"],
        ["x", ".", "ax"],
    ),
    # What an optional class is followed by must survive the class being inlined.
    "an optional class before something": (
        "St -> <sign>, <digits>\nsign -> + | - | epsilon\ndigits -> [[0-9]]+\n",
        ["1", "+12", "-3"],
        ["", "+", "+-1", "1+"],
    ),
    "a class shared by two rules": (
        "St -> <special>, x | <plain>, y\nspecial -> . | (\nplain -> a | b\n",
        [".x", "(x", "ay"],
        [".y", "ax", "x"],
    ),
    # Left factoring: of the start rule, more than once, and next to a rule with the helper's name.
    "a shared beginning": ("St -> a, b | a, c | d\n", ["ab", "ac", "d"], ["a", "abc", "b"]),
    "shared beginnings of shared beginnings": (
        "St -> a, b, c | a, b, d | a, b | a, e\n",
        ["abc", "abd", "ab", "ae"],
        ["a", "abe", "aec"],
    ),
    "a rule with the name of a factoring helper": (
        "St -> a, b | a, c | x, <St_a>\nSt_a -> z\n",
        ["ab", "ac", "xz"],
        ["az", "xb"],
    ),
    "a shared punctuation character": ("St -> (, a | (, b\n", ["(a", "(b"], ["(", "a"]),
    "two shared beginnings after one action": (
        "St -> [aa], x, a | [aa], x, b | [aa], y, c | [aa], y, d\n",
        ["xa", "xb", "yc", "yd"],
        ["x", "xc", "ya"],
    ),
    # Left recursion.
    "left recursion": (
        "expr -> <expr>, +, <term> | <expr>, -, <term> | <term>\nterm -> n | (, <expr>, )\n",
        ["n", "n+n-n", "(n-n)+n"],
        ["", "+n", "n+", "(n"],
    ),
    "a rule with the name of a left-recursion helper": (
        "St -> <St>, x | y, <St_tail>\nSt_tail -> z\n",
        ["yz", "yzxx"],
        ["y", "yx", "yzz"],
    ),
    "left recursion through the alternatives": (
        "expr -> <call> | <member> | i\ncall -> <expr>, (, )\nmember -> <expr>, ., i\n",
        ["i", "i()", "i.i().i()()"],
        ["", "()", "i.", "i(", ".i"],
    ),
    "left recursion through another rule": (
        "St -> <Aa>, x | y\nAa -> <St>, a | b\n",
        ["y", "bx", "yax", "bxax"],
        ["", "b", "ya", "yx"],
    ),
    # Overlapping terminals: the one that spells the character out is meant.
    "a character inside a negative set": (
        'St -> "ca" | [[^ab]]\n',
        ["ca", "d", "!"],
        ["c", "a", "da"],
    ),
    "a character in two alternatives that do the same": (
        "St -> a, x | [[bc]] | c\n",
        ["ax", "b", "c"],
        ["a", "cx"],
    ),
    "a set inside a negative set": (
        'St -> [[xy]], 1 | [[^"]], 2\n',
        ["x1", "y1", "a2"],
        ["x2", "a1", '"2'],
    ),
    # A Q-grammar goes on rather than back, whichever alternative comes first.
    "an optional set before one of its characters": (
        "St -> <Opt>, a\nOpt -> [[ac]] | epsilon\n",
        ["aa", "ca"],
        ["", "a", "ba"],
    ),
    "an optional negative set before one of its characters": (
        "St -> <Opt>, a\nOpt -> [[^b]] | epsilon\n",
        ["aa", "ca"],
        ["", "a", "ba"],
    ),
    "an empty alternative that comes first": (
        "St -> <Opt>, x\nOpt -> epsilon | x, y\n",
        ["xyx"],
        ["", "x", "xy"],
    ),
    # 'other' is what the alternatives next to it do not spell out.
    "other": (
        'St -> \\", <Text>, .\nText -> \\" | \\\\, <Escape>, <Text> | other, <Text>\n'
        'Escape -> n | \\"\n',
        ['"".', '"ab".', '"\\n".', '"a\\"b".'],
        ['"', '"a.', "ab", '"\\x".'],
    ),
    "other, defined by the author": (
        "other = {x}\nSt -> other, y | [[^x]], z\n",
        ["xy", "az"],
        ["xz", "ay", "y"],
    ),
}


@pytest.mark.parametrize("options", LEVELS, ids=["O0", "O1", "O2", "O3", "O3-ranges"])
@pytest.mark.parametrize(("source", "accepted", "rejected"), LANGUAGES.values(), ids=LANGUAGES)
def test_language(source, accepted, rejected, options):
    machine = Machine(generate(source, options))
    assert [text for text in accepted if machine.run(text) is None] == []
    assert [text for text in rejected if machine.run(text) is not None] == []


ACTIONS = {
    "between symbols": ("St -> [aa], x, [bb], y, [cc]\n", "xy", ["aa@0", "bb@1", "cc@2"]),
    "in a repetition": ("St -> (x, [tick])*, [done]\n", "xx", ["tick@1", "tick@2", "done@2"]),
    # A leading action that alternatives share is part of the beginning to factor out.
    "before a shared beginning": (
        "St -> [aa], x, y, [bb] | [aa], x, z, [cc]\n",
        "xz",
        ["aa@0", "cc@2"],
    ),
    "with left recursion": (
        "sum -> <sum>, +, <number>, [add] | <number>\nnumber -> [[0-9]], [push]\n",
        "1+2+3",
        ["push@1", "push@3", "add@3", "push@5", "add@5"],
    ),
    "in an empty alternative": ("St -> a, <Aa>\nAa -> b | [none]\n", "a", ["none@1"]),
    "in JSON": (
        JSON,
        '["a",12,[],true]',
        [
            "array_start@1", "text_start@2", "text_end@4", "number_end@7", "array_start@9",
            "array_end@10", "yes@15", "array_end@16",
        ],
    ),
}  # fmt: skip


@pytest.mark.parametrize("options", LEVELS, ids=["O0", "O1", "O2", "O3", "O3-ranges"])
@pytest.mark.parametrize(("source", "text", "expected"), ACTIONS.values(), ids=ACTIONS)
def test_actions_run_in_place(source, text, expected, options):
    trace = Machine(generate(source, options)).run(text)
    assert trace is not None
    assert [f"{action}@{position}" for action, position in trace] == expected
