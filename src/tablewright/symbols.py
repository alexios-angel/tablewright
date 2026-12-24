"""The data model every stage shares: symbols, productions and grammars.

Everything here is immutable, so a pass takes a grammar and returns a new one. There is no
epsilon symbol: the empty production is the empty tuple.
"""

from collections.abc import Container
from dataclasses import dataclass, replace
from itertools import chain, count
from typing import NamedTuple, TypeGuard


@dataclass(frozen=True, slots=True)
class NonTerminal:
    """A reference to a rule, ``<name>``."""

    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True)
class Terminal:
    """A reference to a named character set, ``name = {...}``."""

    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True)
class Action:
    """A semantic action, ``[name]``. It consumes no input."""

    name: str

    def __str__(self) -> str:
        return self.name


@dataclass(frozen=True, slots=True)
class Atom:
    """One literal character."""

    char: str

    def __str__(self) -> str:
        return self.char


@dataclass(frozen=True, slots=True)
class CharSet:
    """One character out of ``chars``, or any character but those when ``negated``."""

    chars: frozenset[str]
    negated: bool = False

    def __str__(self) -> str:
        return ("sigma-" if self.negated else "") + "{" + "".join(sorted(self.chars)) + "}"

    def __bool__(self) -> bool:
        return self.negated or bool(self.chars)

    def __invert__(self) -> "CharSet":
        return CharSet(self.chars, not self.negated)

    def __and__(self, other: "CharSet") -> "CharSet":
        if self.negated and other.negated:
            return CharSet(self.chars | other.chars, negated=True)
        if self.negated:
            return CharSet(other.chars - self.chars)
        if other.negated:
            return CharSet(self.chars - other.chars)
        return CharSet(self.chars & other.chars)

    def __or__(self, other: "CharSet") -> "CharSet":
        return ~(~self & ~other)

    def __sub__(self, other: "CharSet") -> "CharSet":
        return self & ~other


type AnyTerminal = Terminal | Atom | CharSet  # the symbols that match a character
type Symbol = NonTerminal | AnyTerminal | Action
type Production = tuple[Symbol, ...]
type Rules = dict[str, list[Production]]

# The implicit terminal for any character that the alternatives do not spell out where it stands.
# transforms.resolve_other() defines it in the grammars that use it.
OTHER = "other"


class Use(NamedTuple):
    """A place where a production refers to a rule, and what stands around it."""

    user: str
    name: str
    before: Production
    after: Production


@dataclass(frozen=True, slots=True)
class Grammar:
    """Rules by nonterminal name, the named character sets, and where parsing starts."""

    start: str
    rules: Rules
    terminals: dict[str, CharSet]

    def __str__(self) -> str:
        productions = sum(map(len, self.rules.values()))
        return f"{len(self.rules)} nonterminals, {productions} productions"

    @property
    def symbols(self) -> set[Symbol]:
        """Every symbol that some production uses."""
        return {
            symbol
            for productions in self.rules.values()
            for production in productions
            for symbol in production
        }

    @property
    def references(self) -> dict[str, list[str]]:
        """The rules that each rule refers to, as often as it does."""
        return {
            name: [s.name for body in productions for s in body if isinstance(s, NonTerminal)]
            for name, productions in self.rules.items()
        }

    @property
    def uses(self) -> list[Use]:
        """Every place where some production refers to a rule."""
        return [
            Use(user, symbol.name, production[:index], production[index + 1 :])
            for user, productions in self.rules.items()
            for production in productions
            for index, symbol in enumerate(production)
            if isinstance(symbol, NonTerminal)
        ]

    @property
    def actions(self) -> set[str]:
        """The names of the semantic actions the rules use."""
        return {symbol.name for symbol in self.symbols if isinstance(symbol, Action)}

    def charset(self, symbol: AnyTerminal) -> CharSet:
        """Return the characters a terminal matches."""
        match symbol:
            case Terminal(name):
                return self.terminals[name]
            case Atom(char):
                return CharSet(frozenset(char))
            case _:
                return symbol

    def with_rules(self, rules: Rules) -> "Grammar":
        """Return this grammar with other rules."""
        return replace(self, rules=rules)


def is_terminal(symbol: object) -> TypeGuard[AnyTerminal]:
    """Tell whether ``symbol`` matches a character of the input."""
    return isinstance(symbol, Terminal | Atom | CharSet)


def split_head(production: Production) -> tuple[Production, Production]:
    """Split a production after its first symbol that is not an action."""
    for index, symbol in enumerate(production, start=1):
        if not isinstance(symbol, Action):
            return production[:index], production[index:]
    return production, ()


def describe(production: Production) -> str:
    """Spell a production for a person to read."""
    return " ".join(map(str, production)) or "epsilon"


def fresh_name(base: str, taken: Container[str], separator: str = "") -> str:
    """Return ``base``, or the first of ``base2``, ``base3``... that is not taken."""
    names = chain([base], (f"{base}{separator}{number}" for number in count(2)))
    return next(name for name in names if name not in taken)


def name_fragment(symbol: object) -> str:
    """Spell a symbol so that it can be part of the name of a rule, and so of a C++ struct."""
    if isinstance(symbol, CharSet):
        return "set"
    return "".join(
        char if f"_{char}".isidentifier() else f"x{ord(char):02X}" for char in str(symbol)
    )
