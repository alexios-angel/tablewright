"""The optional passes behind ``-O1`` to ``-O3``: a smaller parser for the same language."""

from collections import defaultdict
from collections.abc import Callable, Mapping

from .analysis import State, compute_first, compute_follow
from .errors import GrammarError
from .logutil import logger, trace
from .symbols import Grammar, NonTerminal, Production, Rules, is_terminal
from .transforms import inline, unique

# What each level does, for the command line's help. optimize() is the implementation.
LEVELS = (
    "no optimization (default)",
    "merge identical nonterminals",
    "-O1, and inline nonterminals that are used once",
    "-O2, and inline nonterminals that have a single production",
)


def optimize(grammar: Grammar, level: int) -> Grammar:
    """Apply the passes of ``level`` and of every level below it.

    They keep an LL(1) grammar LL(1), and a Q-grammar a Q-grammar.
    """
    if level >= 1:
        grammar = merge_identical_rules(grammar)
    if level >= 2:
        grammar = _inline_where(lambda uses, productions: uses == 1, grammar)
        grammar = merge_identical_rules(grammar)
    if level >= 3:
        grammar = _inline_where(lambda uses, productions: productions == 1, grammar)
        grammar = merge_identical_rules(grammar)
    logger.debug("After -O%d: %s", level, grammar)
    return grammar


def merge_identical_rules(grammar: Grammar) -> Grammar:
    """Keep one rule out of each group with the same productions, until no two are alike."""
    while True:
        alike: dict[frozenset[Production], list[str]] = defaultdict(list)
        for name, productions in grammar.rules.items():
            # Two rules that differ only in that each refers to itself are alike.
            alike[frozenset(_rename(p, {name: ""}) for p in productions)].append(name)

        kept = {}
        for names in alike.values():
            survivor = grammar.start if grammar.start in names else names[0]
            kept |= {name: survivor for name in names if name != survivor}
        if not kept:
            return grammar
        trace("merge: %s", kept)
        grammar = grammar.with_rules(
            {
                name: unique(_rename(production, kept) for production in productions)
                for name, productions in grammar.rules.items()
                if name not in kept
            }
        )


def _rename(production: Production, names: Mapping[str, str]) -> Production:
    return tuple(
        NonTerminal(names[symbol.name])
        if isinstance(symbol, NonTerminal) and symbol.name in names
        else symbol
        for symbol in production
    )


class _Inliner:
    """Inlines rules one by one, unless that would change what the parser does.

    Inlining a rule changes neither FIRST nor FOLLOW of any other rule, so both hold throughout,
    and only the rules that used it can run into a conflict.
    """

    def __init__(self, grammar: Grammar) -> None:
        self.grammar = grammar
        self._first = compute_first(grammar.rules)
        self._follow = compute_follow(grammar, self._first)

    def inline_first(self, eligible: Callable[[int, int], bool]) -> bool:
        """Inline the first rule that can be, and tell whether there was one.

        ``eligible`` is asked with how often a rule is used and how many productions it has.
        """
        rules = self.grammar.rules
        users = defaultdict(list)
        for use in self.grammar.uses:
            users[use.name].append(use.user)
        for name, productions in rules.items():
            used_by = users[name]
            if not used_by or not eligible(len(used_by), len(productions)):
                continue
            if name == self.grammar.start or name in used_by or self._would_match_less(name):
                continue
            changed = inline({name: productions}, {user: rules[user] for user in used_by})
            if self._fits(changed):
                trace("inline: %s", name)
                others = {n: changed.get(n, rule) for n, rule in rules.items() if n != name}
                self.grammar = self.grammar.with_rules(others)
                return True
        return False

    def _would_match_less(self, name: str) -> bool:
        """Tell whether a rule that can match nothing depends on being asked first.

        In its own state it takes every character it can. In the state of its user, a negative set
        of it would lose the characters that are spelled out in what follows.
        """
        own, after = (
            [self.grammar.charset(symbol) for symbol in lookaheads if is_terminal(symbol)]
            for lookaheads in (self._first.sets[name], self._follow[name])
        )
        return name in self._first.nullable and any(
            mine.negated and not other.negated and mine & other for mine in own for other in after
        )

    def _fits(self, changed: Rules) -> bool:
        """Tell whether the parser can still choose between the productions of these rules."""
        try:
            for user, productions in changed.items():
                state = State(user, self.grammar, q_grammar=True)
                state.resolve(state.build_row(productions, self._first, self._follow[user]))
        except GrammarError:
            return False
        return True


def _inline_where(eligible: Callable[[int, int], bool], grammar: Grammar) -> Grammar:
    """Inline the rules that ``eligible`` allows, until none is left that can be."""
    inliner = _Inliner(grammar)
    while inliner.inline_first(eligible):
        pass
    return inliner.grammar
