"""CTLL's parser, reading a generated header as text, so that tests need no C++ compiler.

It follows ``ctll/parser.hpp``, down to what would not compile: an exact ``ctll::term`` wins over
the types that convert from it, and two of those that match one character are ambiguous.
"""

import re
from dataclasses import dataclass

_CHAR = re.compile(r"U?'(?:\\x([0-9A-F]+)|\\(.)|([^\\']))'")
_ALIAS = re.compile(r"^\s*using (\w+) = ctll::(\w+)<(.*)>;$", re.MULTILINE)
_RULE = re.compile(r"^\s*static constexpr auto rule\((\w+), (.+)\) -> (.+);$", re.MULTILINE)
_STEP_LIMIT = 10_000

type Trace = list[tuple[str, int]]


class AmbiguousOverload(Exception):
    """Two rules match a character equally well."""


class EndlessParse(Exception):
    """The parser keeps pushing without ever consuming anything."""


@dataclass(frozen=True)
class _Matcher:
    kind: str
    chars: tuple[str, ...]

    def matches(self, char: str) -> bool:
        match self.kind:
            case "neg_set":
                return char not in self.chars
            case "range":
                return self.chars[0] <= char <= self.chars[1]
            case "anything":
                return True
            case _:
                return char in self.chars


def _matcher(kind: str, arguments: str) -> _Matcher:
    found = _CHAR.findall(arguments)
    return _Matcher(kind, tuple(chr(int(code, 16)) if code else a or b for code, a, b in found))


class Machine:
    """The parser that a header describes."""

    def __init__(self, header: str) -> None:
        start = re.search(r"using _start = (\w+);", header)
        assert start
        self._start = start[1]
        self._actions = set(re.findall(r"struct (\w+): ctll::action", header))
        self._matchers = {name: _matcher(kind, args) for name, kind, args in _ALIAS.findall(header)}
        self._matchers["ctll::anything"] = _Matcher("anything", ())
        self.states = set(re.findall(r"struct (\w+) \{\};", header))
        self._rules: dict[str, list[tuple[_Matcher | None, list[str]]]] = {}
        for state, lookahead, target in _RULE.findall(header):
            pushed = re.fullmatch(r"ctll::push<(.*)>", target)
            symbols = pushed[1].split(", ") if pushed else []
            assert self.states >= {state}
            assert {*self.states, *self._actions, *self._matchers} >= set(symbols), symbols
            self._rules.setdefault(state, []).append((self._lookahead(lookahead), symbols))

    def _lookahead(self, spelling: str) -> _Matcher | None:
        """Return what matches a rule's second parameter. None is the end of the input."""
        if spelling == "ctll::epsilon":
            return None
        if inline := re.fullmatch(r"ctll::(\w+)<(.*)>", spelling):
            return _matcher(inline[1], inline[2])
        return self._matchers[spelling]

    def run(self, text: str) -> Trace | None:
        """Return the actions with the positions they ran at, or None if ``text`` is rejected."""
        stack, position, trace = [self._start], 0, []
        for _ in range(_STEP_LIMIT):
            char = text[position] if position < len(text) else None
            if not stack:
                return trace if char is None else None
            top = stack.pop()
            if top in self._actions:
                trace.append((top, position))
            elif char and top in self._matchers and self._matchers[top].matches(char):
                position += 1
            elif top in self.states and (pushed := self.select(top, char)) is not None:
                stack += reversed(pushed)
            else:
                return None
        raise EndlessParse(text)

    def select(self, state: str, char: str | None) -> list[str] | None:
        """Return what a state is replaced by on a character, or None if no rule accepts it."""
        rules = self._rules.get(state, [])
        if char is None:
            candidates = [pushed for matcher, pushed in rules if matcher is None]
        else:
            exact = _Matcher("term", (char,))
            candidates = [pushed for matcher, pushed in rules if matcher == exact] or [
                pushed for matcher, pushed in rules if matcher and matcher.matches(char)
            ]
        if len(candidates) > 1:
            raise AmbiguousOverload(f"{state} on {char!r}")
        return candidates[0] if candidates else None
