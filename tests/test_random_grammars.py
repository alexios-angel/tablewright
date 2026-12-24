#!/usr/bin/env -S uv run pytest
"""Random grammars: whatever is accepted must match what the grammar means, action by action."""

import random
from collections import Counter
from itertools import product

from tablewright import GrammarError, Options
from tablewright.gramparse import parse_gram
from tablewright.pipeline import compile_grammar
from tablewright.symbols import Action, Grammar, NonTerminal
from tests.ctll import Machine, Trace

SEEDS = range(150)
TEXTS = ["".join(text) for length in range(5) for text in product("abc", repeat=length)]


def random_grammar(seed: int) -> str:
    choice = random.Random(seed)
    names = ["St", "Aa", "Bb", "Cc"][: choice.randint(1, 4)]
    terminals = ["a", "b", "c", "[[ab]]", "[[^a]]", "[[^b]]", '"ab"', "b*", "(a, c)+"]
    # Few different symbols, so that they meet each other often.
    symbols = [*choice.sample(terminals, 3), "[act]", *(f"<{name}>" for name in names)]

    def body() -> str:
        return ", ".join(choice.choices(symbols, k=choice.randint(0, 3))) or "epsilon"

    return "".join(
        f"{name} -> {' | '.join(body() for _ in range(choice.randint(1, 3)))}\n" for name in names
    )


def derivations(grammar: Grammar, text: str) -> list[Trace]:
    """Return the actions of every way to derive ``text``, straight from the definition."""
    # For each rule and position that matter: where it can end, with the actions on the way there.
    found: dict[tuple[str, int], set[tuple[int, tuple]]] = {("St", 0): set()}

    def step(symbol, position):
        match symbol:
            case Action(name):
                return {(position, ((name, position),))}
            case NonTerminal(name):
                return found.setdefault((name, position), set())
            case _:
                charset, char = grammar.charset(symbol), text[position : position + 1]
                matches = char and (char in charset.chars) != charset.negated
                return {(position + 1, ())} if matches else set()

    def walk(production, position):
        """Return where a production that begins at ``position`` can end."""
        ways = {(position, ())}
        for symbol in production:
            ways = {(end, t + more) for at, t in ways for end, more in step(symbol, at)}
        return ways

    before, after = 0, 1
    while before != after:
        todo = [(place, body) for place in found for body in grammar.rules[place[0]]]
        for place, body in todo:
            found[place] |= walk(body, place[1])
        before, after = after, len(found) + sum(map(len, found.values()))
    return [list(trace) for end, trace in found["St", 0] if end == len(text)]


def machines_for(grammar: Grammar, q_grammar: bool) -> list[Machine]:
    """Return the parser of every optimization level, or none if the grammar is refused."""
    try:
        compiled = [
            compile_grammar(grammar, Options(q_grammar=q_grammar, optimization=level))
            for level in range(4)
        ]
    except GrammarError:
        return []
    return [Machine(result.output.text) for result in compiled]


def check(machines: list[Machine], expected: list[Trace], text: str, q_grammar: bool, where: str):
    traces = [machine.run(text) for machine in machines]
    assert all(trace == traces[0] for trace in traces), where
    # A Q-grammar prefers to go on, and may miss a match that way. LL(1) never does.
    missed = traces[0] is None and (q_grammar or not expected)
    assert missed or traces[0] in expected, where
    assert q_grammar or len(expected) <= 1, where


def test_accepted_grammars_match_what_they_mean():
    accepted = Counter({True: 0, False: 0})
    for seed, q_grammar in product(SEEDS, (True, False)):
        source = random_grammar(seed)
        grammar = parse_gram(source)
        machines = machines_for(grammar, q_grammar)
        accepted[q_grammar] += bool(machines)
        for text in TEXTS if machines else ():
            where = f"{text!r}, {q_grammar=}, seed {seed}:\n{source}"
            check(machines, derivations(grammar, text), text, q_grammar, where)
    assert min(accepted.values()) > len(SEEDS) / 5, "too few of the grammars were accepted"
