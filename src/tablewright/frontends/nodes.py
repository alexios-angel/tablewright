"""The expressions that every frontend reads its documents into.

A frontend fills in :class:`Definitions`, and :mod:`.lowering` writes them as EDS.
"""

from dataclasses import dataclass, field

from ..symbols import Action, CharSet


@dataclass(frozen=True, slots=True)
class Name:
    """A reference to a rule or a terminal."""

    name: str


@dataclass(frozen=True, slots=True)
class Text:
    """A string of literal characters, its escapes already decoded."""

    text: str
    ignore_case: bool = False


@dataclass(frozen=True, slots=True)
class Regex:
    """A regular expression. It is only parsed if something uses it."""

    pattern: str
    flags: str = ""


@dataclass(frozen=True, slots=True)
class Seq:
    """One expression after another."""

    items: "tuple[Node, ...]"


@dataclass(frozen=True, slots=True)
class Alt:
    """A choice between expressions."""

    branches: "tuple[Node, ...]"


@dataclass(frozen=True, slots=True)
class Repeat:
    """An expression followed by ``*`` or ``+``."""

    node: "Node"
    quantifier: str


@dataclass(frozen=True, slots=True)
class UpTo:
    """At most ``count`` copies of an expression. ``X?`` is up to one."""

    count: int
    node: "Node"


@dataclass(frozen=True, slots=True)
class Complement:
    """Any one character that ``node`` does not match."""

    node: "Node"


@dataclass(frozen=True, slots=True)
class Difference:
    """Any one character that ``left`` matches and ``right`` does not."""

    left: "Node"
    right: "Node"


type Node = (
    Name | Text | Regex | Seq | Alt | Repeat | UpTo | Complement | Difference | CharSet | Action
)

EMPTY = Seq(())

# EDS has no spelling for the complement of nothing, so this says "a newline or anything else".
_NEWLINE = CharSet(frozenset("\n"))
ANY_CHAR = Alt((~_NEWLINE, _NEWLINE))


@dataclass(slots=True)
class Definitions:
    """What a document defines, in document order. The first rule is where parsing starts."""

    rules: list[tuple[str, Node]] = field(default_factory=list)
    terminals: list[tuple[str, Node]] = field(default_factory=list)
    declared: set[str] = field(default_factory=set)  # tokens named without a definition


def quantified(node: Node, quantifier: str) -> Node:
    """Apply ``?``, ``*`` or ``+``."""
    return UpTo(1, node) if quantifier == "?" else Repeat(node, quantifier)


def repeat_between(node: Node, minimum: int, maximum: int | None) -> Node:
    """Expand ``X{2,4}`` to ``X X`` and up to two more, or ``X{2,}`` to ``X X X*``."""
    copies = [node] * minimum
    if maximum is None:
        copies.append(Repeat(node, "*"))
    elif maximum > minimum:
        copies.append(UpTo(maximum - minimum, node))
    return copies[0] if len(copies) == 1 else Seq(tuple(copies))
