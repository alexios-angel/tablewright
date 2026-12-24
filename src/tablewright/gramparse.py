"""The native ``.gram`` dialect, EDS: grammar text in, :class:`Grammar` out.

The syntax itself is in ``eds.lark``. Groupings and repetition only exist in this module: they
become plain rules before any other stage sees the grammar.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cache

from lark import Discard, Lark, Token, Transformer, v_args

from .chartools import EDS_ESCAPES, char_class
from .errors import GrammarError
from .logutil import trace
from .parsing import parse_document
from .symbols import (
    OTHER,
    Action,
    Atom,
    CharSet,
    Grammar,
    NonTerminal,
    Production,
    Rules,
    Symbol,
    Terminal,
    fresh_name,
    name_fragment,
)


@dataclass(frozen=True, slots=True)
class _String:
    """A quoted string, its escapes still in place. It stands for one atom per character."""

    raw: str

    def __str__(self) -> str:
        return self.raw


@dataclass(frozen=True, slots=True)
class _Group:
    """A parenthesized sequence. An explicit ``epsilon`` is the empty one."""

    items: "tuple[_Item, ...]"


@dataclass(frozen=True, slots=True)
class _Repeat:
    """``X+``, or ``X*`` if not ``at_least_once``."""

    item: "_Item"
    at_least_once: bool


type _FlatItem = Symbol | _String
type _Item = _FlatItem | _Group | _Repeat


def parse_gram(source: str, filename: str = "<grammar>") -> Grammar:
    """Read a ``.gram`` grammar and check that it defines every name it uses."""
    reader = _Reader()
    alternatives, terminals = parse_document(_parser(), reader, source, filename)
    if not alternatives:
        raise GrammarError(f"{filename} defines no rules")

    repetitions = _Repetitions({*alternatives, *terminals, *reader.actions})
    rules = {
        name: [_spell_out(repetitions.flatten(body)) for body in bodies]
        for name, bodies in alternatives.items()
    }
    grammar = Grammar(next(iter(rules)), rules | repetitions.rules, terminals)
    _check_names(grammar)
    return grammar


@cache
def _parser() -> Lark:
    return Lark.open("eds.lark", rel_to=__file__)


@v_args(inline=True)
class _Reader(Transformer):
    """Turns the parse tree into each rule's alternatives and each terminal's characters."""

    def __init__(self) -> None:
        super().__init__()
        self.actions: set[str] = set()

    def start(self, *statements):
        alternatives: dict[str, list[tuple[_Item, ...]]] = {}
        terminals: dict[str, CharSet] = {}
        for name, definition in statements:
            if isinstance(definition, CharSet):
                terminals[name] = definition
            else:  # a rule may be spread over several statements
                alternatives.setdefault(name, []).extend(definition)
        return alternatives, terminals

    def _discard(self, *_):
        return Discard

    comment = _discard

    def set_definition(self, name: Token, _assign: Token, *body):
        # A body of two is the "sigma -" marker of a negative set, then its members.
        return str(name), CharSet(body[-1], negated=len(body) == 2)

    def minus_sigma(self):
        return True

    def set_body(self, chars: frozenset[str]):
        return chars

    def set_contents(self, *atoms: Token):
        return frozenset(map(EDS_ESCAPES.text, atoms))

    def rule_statement(self, name: Token, _produces: Token, alternatives):
        return str(name), alternatives

    def rule_list(self, *alternatives):
        return alternatives

    def rule(self, *label_and_items):
        return label_and_items[-1]

    def _items(self, *items: _Item):
        return items

    rule_content = _items
    rule_empty = _items
    group_content = _items

    def epsilon(self, _token: Token):
        return _Group(())

    def group(self, items: tuple[_Item, ...]):
        return _Group(items)

    def quantified(self, item: _Item, quantifier: Token):
        return _Repeat(item, at_least_once=quantifier == "+")

    def atom(self, char: Token):
        return Atom(EDS_ESCAPES.text(char))

    def string(self, text: Token):
        return _String(str(text))

    def range(self, token: Token):
        body = token[2:-2]
        members = EDS_ESCAPES.decode(body.removeprefix("^"))
        if not members:
            raise GrammarError(f"the range {token} is empty")
        return CharSet(char_class(members, token), negated=body.startswith("^"))

    def terminal(self, name: Token, *_):
        return Terminal(str(name))

    def non_terminal(self, name: Token):
        return NonTerminal(str(name))

    def semantic_action(self, name: Token):
        self.actions.add(str(name))
        return Action(str(name))


class _Repetitions:
    """Rewrites groupings and repetition as plain rules.

    ``X+`` becomes ``X, <X_anon>`` and ``X*`` becomes ``<X_anon>``, where the helper rule is
    ``X_anon -> X, <X_anon> | epsilon``. Equal bodies share one helper.
    """

    def __init__(self, taken: set[str]) -> None:
        self.rules: Rules = {}
        self._taken = taken
        self._helpers: dict[tuple[_FlatItem, ...], NonTerminal] = {}

    def flatten(self, items: Iterable[_Item]) -> tuple[_FlatItem, ...]:
        """Return ``items`` without groupings and repetition, innermost expanded first."""
        flat: list[_FlatItem] = []
        for item in items:
            match item:
                case _Group(inner):
                    flat += self.flatten(inner)
                case _Repeat():
                    flat += self._repeat(item)
                case _:
                    flat.append(item)
        return tuple(flat)

    def _repeat(self, repeat: _Repeat) -> tuple[_FlatItem, ...]:
        body = self.flatten([repeat.item])
        if not body:  # repeating nothing is still nothing
            return ()
        helper = self._helper(body)
        return (*body, helper) if repeat.at_least_once else (helper,)

    def _helper(self, body: tuple[_FlatItem, ...]) -> NonTerminal:
        if body not in self._helpers:
            name = fresh_name(_helper_name(body), self._taken)
            self._taken.add(name)
            self._helpers[body] = NonTerminal(name)
            self.rules[name] = [_spell_out((*body, NonTerminal(name))), ()]
            trace(
                "repetition helper: %s -> %s <%s> | epsilon", name, " ".join(map(str, body)), name
            )
        return self._helpers[body]


def _helper_name(body: tuple[_FlatItem, ...]) -> str:
    """Name a repetition after its first symbols, avoiding the names C++ reserves."""
    base = "_".join(map(name_fragment, body[:2])) + ("_seq" if len(body) > 2 else "")
    base = re.sub("__+", "_", base).lstrip("_") or "group"
    return ("n" if base[0].isdigit() else "") + f"{base}_anon"


def _spell_out(items: Iterable[_FlatItem]) -> Production:
    """Replace every quoted string by its characters."""
    production: list[Symbol] = []
    for item in items:
        if isinstance(item, _String):
            production += map(Atom, EDS_ESCAPES.text(item.raw))
        else:
            production.append(item)
    return tuple(production)


def _check_names(grammar: Grammar) -> None:
    """Refuse names that nothing defines, and names that would be defined twice in the output."""
    for kind, defined in (NonTerminal, grammar.rules), (Terminal, {OTHER, *grammar.terminals}):
        used = {symbol.name for symbol in grammar.symbols if isinstance(symbol, kind)}
        if unknown := sorted(used.difference(defined)):
            raise GrammarError(f"Unknown {kind.__name__.lower()}(s): {', '.join(unknown)}")
    if both := sorted(grammar.actions.intersection(grammar.rules)):
        raise GrammarError(f"used as a rule and as an action: {', '.join(both)}")
