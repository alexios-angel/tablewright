"""The rewrites that turn a grammar as written into one a (q)LL(1) table can be built for.

Each pass takes a grammar and returns one for the same language. ``pipeline.NORMALIZATION`` lists
them in order.
"""

from collections.abc import Iterable
from dataclasses import replace
from functools import reduce
from itertools import chain, product
from operator import or_

from .analysis import First, closure, compute_first
from .errors import GrammarError
from .logutil import logger, trace
from .symbols import (
    OTHER,
    Action,
    AnyTerminal,
    CharSet,
    Grammar,
    NonTerminal,
    Production,
    Rules,
    Terminal,
    describe,
    fresh_name,
    is_terminal,
    name_fragment,
    split_head,
)


def unique(productions: Iterable[Production]) -> list[Production]:
    """Drop repeated productions, keeping the first of each."""
    return list(dict.fromkeys(productions))


def inline(inlined: Rules, rules: Rules) -> Rules:
    """Return ``rules`` with each use of an ``inlined`` rule replaced by each of its productions."""

    def expansions(production: Production) -> Iterable[Production]:
        choices = [
            inlined[symbol.name]
            if isinstance(symbol, NonTerminal) and symbol.name in inlined
            else [(symbol,)]
            for symbol in production
        ]
        return (tuple(chain.from_iterable(choice)) for choice in product(*choices))

    return {
        name: unique(chain.from_iterable(map(expansions, productions)))
        for name, productions in rules.items()
    }


def eliminate_left_recursion(grammar: Grammar) -> Grammar:
    """Rewrite left-recursive rules, which would never consume anything, as right-recursive ones.

    This is Paull's algorithm, applied only to rules that are left-recursive: in each cycle,
    later rules are substituted into earlier ones until the recursion is immediate, and then
    ``A -> <A>, x | y`` becomes ``A -> y, <A_tail>`` and ``A_tail -> x, <A_tail> | epsilon``.
    The rule through which the grammar enters a cycle usually comes first, so that one ends up
    without a detour, and the rewritten rules that nothing uses any more are dropped.

    Raises:
        GrammarError: If some left recursion cannot be rewritten that way.
    """
    rules = dict(grammar.rules)
    taken = {*rules, *grammar.actions}
    begins = {
        name: [p[0].name for p in productions if p and isinstance(p[0], NonTerminal)]
        for name, productions in rules.items()
    }
    reach = {name: closure(begins, name) for name in rules}
    recursive = [name for name in reversed(rules) if name in reach[name]]
    for index, name in enumerate(recursive):
        for done in [done for done in recursive[:index] if name in reach[done]]:
            rules[name] = _expand_beginnings(rules[name], done, rules[done])
        _remove_immediate_left_recursion(rules, name, taken)

    rewritten = {*recursive, *(rules.keys() - grammar.rules.keys())}
    kept = {grammar.start, *(rules.keys() - rewritten)}
    kept |= closure(grammar.with_rules(rules).references, *kept)
    rules = {name: rule for name, rule in rules.items() if name in kept}
    _refuse_hidden_left_recursion(rules)
    return grammar.with_rules(rules)


def _expand_beginnings(
    productions: list[Production], name: str, bodies: list[Production]
) -> list[Production]:
    """Put each of ``bodies`` in the place of ``name`` where a production begins with it."""
    return [
        expanded
        for production in productions
        for expanded in (
            [body + production[1:] for body in bodies]
            if production[:1] == (NonTerminal(name),)
            else [production]
        )
    ]


def _remove_immediate_left_recursion(rules: Rules, name: str, taken: set[str]) -> None:
    """Rewrite the productions of ``name`` that begin with ``name`` itself."""
    itself = NonTerminal(name)
    productions = [production for production in rules[name] if production != (itself,)]
    steps = [production[1:] for production in productions if production[:1] == (itself,)]
    bases = [production for production in productions if production[:1] != (itself,)]
    if not bases:
        raise GrammarError(
            f"every alternative of '{name}' begins with '{name}' again, so it can never match"
        )
    rules[name] = bases
    if steps:
        tail = NonTerminal(fresh_name(f"{name}_tail", taken))
        taken.add(tail.name)
        rules[name] = [(*base, tail) for base in bases]
        rules[tail.name] = [*((*step, tail) for step in steps), ()]
        logger.debug("Rewrote the left recursion in '%s' with the helper '%s'", name, tail)


def _refuse_hidden_left_recursion(rules: Rules) -> None:
    """Report rules that can reach themselves past actions and symbols that match nothing."""
    first = compute_first(rules)

    def begins(production: Production) -> Iterable[str]:
        for symbol in production:
            if isinstance(symbol, NonTerminal):
                yield symbol.name
            if not first.can_be_empty(symbol):
                return

    successors = {
        name: list(chain.from_iterable(map(begins, productions)))
        for name, productions in rules.items()
    }
    if hidden := [name for name in rules if name in closure(successors, name)]:
        raise GrammarError(
            f"left recursion that cannot be eliminated in: {', '.join(hidden)}. An action, or a "
            "symbol that can match nothing, comes before the recursive use. (X* and X+ are "
            "recursive too, so X has to match something.)"
        )


def left_factor(grammar: Grammar) -> Grammar:
    """Move what follows a shared beginning into a helper rule.

    ``A -> x, y | x, z`` becomes ``A -> x, <A_x>`` and ``A_x -> y | z``: one lookahead cannot
    choose between two alternatives that begin with the same symbol.
    """
    taken = {*grammar.rules, *grammar.actions}
    factored: Rules = {}

    def factor(name: str, productions: Iterable[Production]) -> None:
        endings: dict[Production, dict[Production, None]] = {}
        for production in productions:
            head, rest = split_head(production)
            endings.setdefault(head, {})[rest] = None

        result: list[Production] = []
        for head, rests in endings.items():
            if len(rests) == 1:
                result.append(head + next(iter(rests)))
                continue
            helper = fresh_name(f"{name}_{name_fragment(head[0])}", taken)
            taken.add(helper)
            trace("factor: %s -> '%s' <%s>", name, describe(head), helper)
            result.append((*head, NonTerminal(helper)))
            factor(helper, sorted(rests, key=bool))  # the empty ending first
        factored[name] = result

    for name, productions in grammar.rules.items():
        factor(name, productions)
    return grammar.with_rules(factored)


def resolve_other(grammar: Grammar) -> Grammar:
    """Define ``other``: any character that no alternative spells out where ``other`` stands.

    The whole grammar shares one set, so a character excluded in one place is excluded in all.
    """
    if OTHER in grammar.terminals or Terminal(OTHER) not in grammar.symbols:
        return grammar

    first = compute_first(grammar.rules)
    excluded = CharSet(frozenset())
    for name, productions in grammar.rules.items():
        excluded = reduce(or_, map(grammar.charset, _beside_other(productions, first)), excluded)
        if excluded.negated:
            raise GrammarError(
                f"'{name}' has a negative set next to 'other', so what is left for 'other' "
                "cannot be worked out"
            )
    logger.debug("'other' is any character except %s", sorted(excluded.chars))
    return replace(grammar, terminals={OTHER: ~excluded, **grammar.terminals})


def _beside_other(productions: list[Production], first: First) -> Iterable[AnyTerminal]:
    """Return the terminals that alternatives can have in a place where one has ``other``."""
    other = Terminal(OTHER)
    # An action consumes nothing, so it does not take up a place.
    bodies = [tuple(s for s in p if not isinstance(s, Action)) for p in productions]
    places = {place for body in bodies for place, symbol in enumerate(body) if symbol == other}
    for place, body in product(places, bodies):
        lookaheads, _ = first.of(body[place:])
        yield from filter(is_terminal, lookaheads.keys() - {other})


def inline_character_classes(grammar: Grammar) -> Grammar:
    """Inline the rules that only choose between single terminals.

    Next to ``special -> dot | open``, the alternatives ``<special>, x | dot, x`` look like a
    conflict. Once both spell out the same terminal, one of them is a plain duplicate.
    """
    classes = {
        name: productions
        for name, productions in grammar.rules.items()
        if name != grammar.start
        and all(not p or (len(p) == 1 and is_terminal(p[0])) for p in productions)
    }
    for use in grammar.uses:
        members = classes.get(use.name, [])
        # Inlining several members copies what comes before them, and factoring has just merged
        # such copies.
        copies_start = use.before and len(members) > 1
        # If what follows an optional class can begin with one of its members, only the class's
        # own state can tell them apart.
        precedes_input = () in members and any(not isinstance(s, Action) for s in use.after)
        if copies_start or precedes_input:
            del classes[use.name]
    others = {name: rule for name, rule in grammar.rules.items() if name not in classes}
    return grammar.with_rules(inline(classes, others))
