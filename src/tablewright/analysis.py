"""What a grammar can match: FIRST, FOLLOW, and the (q)LL(1) parse table built from them."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from operator import attrgetter

from .errors import GrammarError
from .symbols import (
    Action,
    AnyTerminal,
    CharSet,
    Grammar,
    NonTerminal,
    Production,
    Rules,
    Symbol,
    describe,
    is_terminal,
    split_head,
)


@dataclass(frozen=True, slots=True)
class EndOfInput:
    """The lookahead after the last character."""

    def __str__(self) -> str:
        return "<end>"


@dataclass(frozen=True, slots=True)
class Consume:
    """In a transition, the terminal that the lookahead has just matched."""

    def __str__(self) -> str:
        return "<consume>"


END = EndOfInput()
CONSUME = Consume()

type Lookahead = AnyTerminal | EndOfInput
# An ordered set. The order of the rules in the output follows from it, so it must not depend on
# the hash seed the way a set's order does.
type Lookaheads = dict[Lookahead, None]


def closure(successors: Mapping[str, Iterable[str]], *starts: str) -> set[str]:
    """Return every name that following ``successors`` from any of ``starts`` leads to.

    A start itself is only among them if something leads back to it.
    """
    found: set[str] = set()
    pending = [*starts]
    while pending:
        new = set(successors[pending.pop()]) - found
        found |= new
        pending += new
    return found


@dataclass(frozen=True, slots=True)
class First:
    """What each nonterminal can begin with, and which ones can match nothing at all."""

    sets: dict[str, Lookaheads]
    nullable: set[str]

    def can_be_empty(self, symbol: Symbol) -> bool:
        """Tell whether a symbol can match nothing, which an action always does."""
        if isinstance(symbol, NonTerminal):
            return symbol.name in self.nullable
        return isinstance(symbol, Action)

    def of(self, production: Production) -> tuple[Lookaheads, bool]:
        """Return what ``production`` can begin with, and whether it can match nothing."""
        lookaheads: Lookaheads = {}
        for symbol in production:
            if isinstance(symbol, NonTerminal):
                lookaheads |= self.sets[symbol.name]
            elif not isinstance(symbol, Action):
                lookaheads[symbol] = None
            if not self.can_be_empty(symbol):
                return lookaheads, False
        return lookaheads, True

    def learn(self, name: str, production: Production) -> bool:
        """Take in what a production of ``name`` can begin with, and tell whether it was news."""
        lookaheads, nullable = self.of(production)
        news = _extend(self.sets[name], lookaheads) or (nullable and name not in self.nullable)
        if nullable:
            self.nullable.add(name)
        return news


def _extend(known: Lookaheads, more: Lookaheads) -> bool:
    """Add to the lookaheads that are known, and tell whether any was new."""
    size = len(known)
    known.update(more)
    return len(known) > size


def compute_first(rules: Rules) -> First:
    """Compute FIRST for every nonterminal, iterating to a fixed point."""
    first = First({name: {} for name in rules}, set())
    all_productions = [(name, p) for name, productions in rules.items() for p in productions]
    changed = True
    while changed:
        changed = False
        for name, production in all_productions:
            changed |= first.learn(name, production)
    return first


def compute_follow(grammar: Grammar, first: First) -> dict[str, Lookaheads]:
    """Compute FOLLOW, what can come right after each nonterminal, to a fixed point."""
    follow: dict[str, Lookaheads] = {name: {} for name in grammar.rules}
    follow[grammar.start][END] = None
    uses = [(use, *first.of(use.after)) for use in grammar.uses]
    changed = True
    while changed:
        changed = False
        for use, after, nullable in uses:
            reachable = after | follow[use.user] if nullable else after
            changed |= _extend(follow[use.name], reachable)
    return follow


@dataclass(frozen=True, slots=True)
class Cell:
    """A parse-table entry: the production to expand to, and why.

    A shift begins with the lookahead. Otherwise the production matches nothing, and the
    lookahead is what may follow it.
    """

    production: Production
    shift: bool


type Row = dict[Lookahead, Cell]


@dataclass(slots=True, eq=False)
class Transition:
    """One move of the parser: on any of these lookaheads, replace the state by ``pushes``."""

    pushes: tuple[Symbol | Consume, ...]
    chars: set[str] = field(default_factory=set)
    # Negative sets, each with what the transitions that rank higher leave of it.
    negated: list[tuple[AnyTerminal, CharSet]] = field(default_factory=list)
    at_end: bool = False

    def add(self, lookahead: AnyTerminal, remaining: CharSet) -> None:
        """Make this move on what is left of a lookahead."""
        if remaining.negated:
            self.negated.append((lookahead, remaining))
        else:
            self.chars |= remaining.chars


@dataclass(frozen=True, slots=True)
class ParseTable:
    """The parser a grammar describes, with the sets it was derived from.

    ``rows`` has the terminals as the grammar names them. ``transitions`` is what a generator
    renders: in each state, every character selects at most one transition.
    """

    first: First
    follow: dict[str, Lookaheads]
    rows: dict[str, Row]
    transitions: dict[str, list[Transition]]


def build_parse_table(grammar: Grammar, *, q_grammar: bool = True) -> ParseTable:
    """Choose a production for every nonterminal and lookahead.

    Classic LL(1) wants that choice to be unique. A Q-grammar, which is what CTLL parses, ranks
    the candidates: a shift wins over a production that matches nothing, and a character that an
    alternative spells out wins over a negative set that merely includes it.

    Raises:
        GrammarError: If two productions compete for a lookahead.
    """
    first = compute_first(grammar.rules)
    follow = compute_follow(grammar, first)
    rows = {}
    transitions = {}
    for name, productions in grammar.rules.items():
        state = State(name, grammar, q_grammar)
        rows[name] = state.build_row(productions, first, follow[name])
        transitions[name] = state.resolve(rows[name])
    return ParseTable(first, follow, rows, transitions)


@dataclass(frozen=True, slots=True)
class _Claim:
    """A cell that asks for the characters of its lookahead, to make its move on them."""

    lookahead: AnyTerminal
    charset: CharSet
    cell: Cell
    move: Transition

    @property
    def rank(self) -> tuple[bool, bool]:
        """In a Q-grammar the lower rank wins: a shift, and among those a spelled-out character."""
        return not self.cell.shift, self.charset.negated


@dataclass(frozen=True, slots=True)
class State:
    """Builds the part of a parse table that belongs to one nonterminal."""

    name: str
    grammar: Grammar
    q_grammar: bool

    def build_row(self, productions: list[Production], first: First, follow: Lookaheads) -> Row:
        """Choose between productions by the names of their terminals."""
        candidates: list[tuple[Lookahead, Cell]] = []
        for production in productions:
            lookaheads, nullable = first.of(production)
            candidates += [(lookahead, Cell(production, shift=True)) for lookahead in lookaheads]
            if nullable:
                candidates += [(lookahead, Cell(production, shift=False)) for lookahead in follow]

        row: Row = {}
        for lookahead, cell in candidates:
            rival = row.get(lookahead)
            if rival and (not self.q_grammar or rival.shift == cell.shift):
                raise self._conflict(lookahead, rival, cell)
            if not rival or cell.shift:
                row[lookahead] = cell
        return row

    def resolve(self, row: Row) -> list[Transition]:
        """Choose between productions by character, since different terminals can share some.

        Cells that lead to the same parser move become one transition.
        """
        moves = self._moves(row)
        if END in row:
            moves[row[END].production].at_end = True

        claims = [
            _Claim(lookahead, self.grammar.charset(lookahead), cell, moves[cell.production])
            for lookahead, cell in row.items()
            if is_terminal(lookahead)
        ]
        claims.sort(key=attrgetter("rank"))
        claimed = CharSet(frozenset())
        for index, claim in enumerate(claims):
            remaining = claim.charset - claimed
            if remaining != claim.charset:
                self._check_rivals(claim, claims[:index])
            claimed |= claim.charset
            claim.move.add(claim.lookahead, remaining)
        transitions = dict.fromkeys(moves.values())
        return [move for move in transitions if move.chars or move.negated or move.at_end]

    def _moves(self, row: Row) -> dict[Production, Transition]:
        """Return the move that each production stands for. Those that do the same share one."""
        by_effect: dict[tuple, Transition] = {}
        moves: dict[Production, Transition] = {}
        for production in dict.fromkeys(cell.production for cell in row.values()):
            pushes = _pushes(production)
            effect = tuple(map(self._characters, pushes))
            moves[production] = by_effect.setdefault(effect, Transition(pushes))
        return moves

    def _check_rivals(self, claim: _Claim, earlier: list[_Claim]) -> None:
        """Refuse a claim to characters that another move has, unless that one ranks higher."""
        for rival in earlier:
            shared = rival.charset & claim.charset
            outranked = self.q_grammar and rival.rank < claim.rank
            if shared and rival.move is not claim.move and not outranked:
                raise self._conflict(shared, rival.cell, claim.cell)

    def _characters(self, symbol: Symbol | Consume) -> Symbol | Consume:
        """Replace a terminal by its characters: two names for one set are the same move."""
        return self.grammar.charset(symbol) if is_terminal(symbol) else symbol

    def _conflict(self, lookahead: Lookahead, one: Cell, other: Cell) -> GrammarError:
        model = "(q)LL(1)" if self.q_grammar else "LL(1)"
        return GrammarError(
            f"Grammar is not {model}: conflict in nonterminal '{self.name}' "
            f"on lookahead '{lookahead}':\n"
            f"    {self.name} -> {describe(one.production)}\n"
            f"    {self.name} -> {describe(other.production)}"
        )


def _pushes(production: Production) -> tuple[Symbol | Consume, ...]:
    """Return what replaces the state: the production, less a terminal the lookahead matched."""
    head, rest = split_head(production)
    if head and is_terminal(head[-1]):
        return (*head[:-1], CONSUME, *rest)
    return production
