#!/usr/bin/env -S uv run pytest
"""Grammars in other languages, translated to EDS."""

import pytest

from tablewright import convert_to_eds, generate
from tablewright.frontends import FRONTENDS
from tests.ctll import Machine


def test_an_unknown_language_is_refused():
    with pytest.raises(ValueError, match="unknown grammar language 'yacc'; use eds"):
        convert_to_eds("", "yacc")


def test_a_frontend_only_has_to_be_listed(monkeypatch):
    monkeypatch.setitem(FRONTENDS, "words", lambda source, filename: f'St -> "{source.strip()}"')
    assert Machine(generate("hello\n", language="words")).run("hello") == []
