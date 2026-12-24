#!/usr/bin/env -S uv run pytest
"""The generated C++: how characters are written in it."""

import pytest

from tablewright.chartools import decompose_into_runs
from tablewright.generators.cpp_ctll import char_literal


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
