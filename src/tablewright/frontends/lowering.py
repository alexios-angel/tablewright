"""Writing what a frontend read as EDS, the native ``.gram`` dialect."""

import re
from collections.abc import Container, Iterable, Mapping
from functools import reduce
from itertools import count
from operator import or_

from ..chartools import NAMED_ESCAPES, decompose_into_runs, fold_case
from ..errors import GrammarError
from ..symbols import Action, CharSet, fresh_name
from .nodes import (
    Alt,
    Complement,
    Definitions,
    Difference,
    Name,
    Node,
    Regex,
    Repeat,
    Seq,
    Text,
    UpTo,
)
from .regex import parse_regex

_EDS_NAME = re.compile(r"[a-zA-Z][a-zA-Z_0-9]+")
_RESERVED_NAMES = frozenset({"epsilon", "empty", "sigma", "other"})


def to_eds(definitions: Definitions, *, empty_names: Container[str] = ()) -> str:
    """Write a frontend's definitions as EDS text.

    A terminal that is one character out of a set stays a terminal. Any other becomes a rule:
    CTLL has no lexer, so the grammar itself has to recognize tokens character by character.

    Args:
        definitions: What the document defines.
        empty_names: Names that stand for the empty string unless the document defines them.
    """
    if not definitions.rules:
        raise GrammarError("the grammar contains no parser rules")

    expressions = dict([*definitions.rules, *definitions.terminals])
    rules = list(definitions.rules)
    sets = {}
    for name, node in definitions.terminals:
        charset = charset_of(node, expressions)
        if charset is None:
            rules.append((name, node))
        else:
            sets[name] = charset

    names = _legal_names([*(name for name, _ in rules), *sets])
    writer = _Writer(
        references={name: eds if name in sets else f"<{eds}>" for name, eds in names.items()},
        expressions=expressions,
        empty_names=empty_names,
        taken=set(names.values()),
    )
    lines = [f"{names[name]} = {_spell_definition(charset)}" for name, charset in sets.items()]
    lines += [writer.rule(names[name], node) for name, node in rules]
    lines += writer.helpers

    if writer.undefined:
        message = f"the grammar references undefined names: {', '.join(sorted(writer.undefined))}"
        if writer.undefined & definitions.declared:
            message += " (declaring a token is not enough: CTLL has no external lexer to supply it)"
        raise GrammarError(message)
    return "\n".join(lines) + "\n"


def charset_of(
    node: Node, expressions: Mapping[str, Node], visiting: frozenset[str] = frozenset()
) -> CharSet | None:
    """Return the characters ``node`` matches, or None if it does not match exactly one."""

    def of(inner: Node) -> CharSet | None:
        return charset_of(inner, expressions, visiting)

    match node:
        case CharSet():
            return node
        case Text(text, ignore_case) if len(text) == 1:
            return CharSet(fold_case(text) if ignore_case else frozenset(text))
        case Regex(pattern, flags):
            return of(parse_regex(pattern, flags))
        case Name(name) if name in expressions and name not in visiting:
            return charset_of(expressions[name], expressions, visiting | {name})
        case Seq([only]) | Alt([only]):
            return of(only)
        case Alt(branches):
            parts = [part for part in map(of, branches) if part and not part.negated]
            # A union with a negative set may be every character, which EDS cannot spell.
            return reduce(or_, parts) if len(parts) == len(branches) else None
        case Complement(inner):
            excluded = of(inner)
            return ~excluded if excluded else None
        case Difference(left, right):
            included, excluded = of(left), of(right)
            return included - excluded if included and excluded else None
        case _:
            return None


class _Writer:
    """Writes expressions as EDS, moving what EDS cannot say inline into helper rules."""

    def __init__(
        self,
        references: Mapping[str, str],
        expressions: Mapping[str, Node],
        empty_names: Container[str],
        taken: set[str],
    ) -> None:
        self.helpers: list[str] = []
        self.undefined: set[str] = set()
        self._references = references
        self._expressions = expressions
        self._empty_names = empty_names
        self._taken = taken
        self._numbers = count(1)

    def rule(self, name: str, node: Node) -> str:
        """Return the rule ``name -> node``. Helpers it needs are added to ``helpers``."""
        branches = node.branches if isinstance(node, Alt) else (node,)
        return f"{name} -> {' | '.join(map(self._sequence, branches))}"

    def _sequence(self, node: Node) -> str:
        items = node.items if isinstance(node, Seq) else (node,)
        return ", ".join(token for item in items for token in self._tokens(item)) or "epsilon"

    def _tokens(self, node: Node) -> list[str]:
        """Return the EDS symbols that spell ``node``. There are none if it is empty."""
        match node:
            case Seq(()) | Text("") | Repeat(Seq(())):
                return []
            case Name(name):
                if name in self._references:
                    return [self._references[name]]
                if name not in self._empty_names:
                    self.undefined.add(name)
                return []
            case Action(name):
                if not _EDS_NAME.fullmatch(name) or name in _RESERVED_NAMES:
                    raise GrammarError(
                        f"semantic action name {name!r} is not usable: it needs two or more "
                        "characters, a leading letter, and must not be a reserved word"
                    )
                return [f"[{name}]"]
            case Text(text, ignore_case=True):
                return [_spell_set(CharSet(fold_case(char))) for char in text]
            case Text(text):
                if len(text) == 1:
                    return [_spell(text, _ATOM_SYNTAX)]
                return ['"' + "".join(_spell(char, _STRING_SYNTAX) for char in text) + '"']
            case Regex(pattern, flags):
                return self._tokens(parse_regex(pattern, flags))
            case CharSet():
                return [_spell_set(node)]
            case Complement() | Difference():
                charset = charset_of(node, self._expressions)
                if charset is None:
                    raise GrammarError(
                        "a set complement or difference is only translatable when its operands "
                        "are character sets: classes, single characters, or names of those"
                    )
                if not charset:
                    raise GrammarError("a set difference removes every character")
                return [_spell_set(charset)]
            case UpTo(count, inner):
                return [self._up_to(count, inner)]
            case Repeat(inner, quantifier):
                tokens = self._tokens(inner)
                if len(tokens) > 1:
                    tokens = [self._helper("repeat", inner)]
                return [token + quantifier for token in tokens]
            case _:
                return [self._helper("group", node)]

    def _helper(self, purpose: str, node: Node) -> str:
        """Define a rule for ``node`` and return a reference to it."""
        name = self._new_name(purpose)
        self.helpers.append(self.rule(name, node))
        return f"<{name}>"

    def _up_to(self, count: int, node: Node) -> str:
        """Define nested options, ``(X (X X?)?)?`` for up to three, and refer to the outer one."""
        # This is a loop because a few hundred copies nest deeper than Python can recurse.
        options = []
        for remaining in range(count - 1, -1, -1):
            name = self._new_name("optional")
            options.append((name, self._sequence(Seq((node,)) if remaining else node)))
        inner = ""
        for name, copy in reversed(options):
            self.helpers.append(f"{name} -> {copy}{inner} | epsilon")
            inner = f", <{name}>"
        return f"<{options[0][0]}>"

    def _new_name(self, purpose: str) -> str:
        names = (f"tw_{purpose}_{number}" for number in self._numbers)
        return next(name for name in names if name not in self._taken)


def _legal_names(names: Iterable[str]) -> dict[str, str]:
    """Give every name a legal and unique EDS spelling, its own if possible."""
    legal: dict[str, str] = {}
    taken = set(_RESERVED_NAMES)
    for name in dict.fromkeys(names):
        usable = _EDS_NAME.fullmatch(name) and name not in taken
        legal[name] = name if usable else fresh_name(f"tw_{name}", taken, separator="_")
        taken.add(legal[name])
    return legal


# The characters that mean something in each place a character can be written.
_ATOM_SYNTAX = ',(){}<>[]|"*+@\\# '
_RANGE_SYNTAX = "]^-\\ "
_STRING_SYNTAX = '"\\'
_ESCAPES = {char: f"\\{letter}" for letter, char in NAMED_ESCAPES.items()}


def _spell(char: str, syntax: str) -> str:
    """Spell a character, escaping it if it is part of the ``syntax`` around it."""
    if char in _ESCAPES:
        return _ESCAPES[char]
    if char in syntax and char != " ":  # no EDS symbol can contain a space, even escaped
        return f"\\{char}"
    if char not in syntax and " " <= char <= "~":
        return char
    return f"\\x{ord(char):02x}" if char.isascii() else f"\\u{{{ord(char):x}}}"


def _spell_definition(charset: CharSet) -> str:
    """Spell a character set as the definition of a named one."""
    members = ", ".join(_spell(char, _ATOM_SYNTAX) for char in sorted(charset.chars))
    return f"{'sigma - ' if charset.negated else ''}{{{members}}}"


def _spell_set(charset: CharSet) -> str:
    """Spell a character set as the shortest EDS symbol for it."""
    if len(charset.chars) == 1 and not charset.negated:
        return _spell(*charset.chars, _ATOM_SYNTAX)
    runs, rest = decompose_into_runs(charset.chars)
    members = [
        *(
            (low, f"{_spell(low, _RANGE_SYNTAX)}-{_spell(high, _RANGE_SYNTAX)}")
            for low, high in runs
        ),
        *((char, _spell(char, _RANGE_SYNTAX)) for char in rest),
    ]
    body = "".join(spelling for _, spelling in sorted(members))
    return f"[[{'^' if charset.negated else ''}{body}]]"
