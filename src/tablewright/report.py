"""Grammars and parse tables, spelled out for people and for other tools."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass
from importlib.metadata import version
from typing import TYPE_CHECKING, Any

from .analysis import Lookaheads, ParseTable, closure, compute_first
from .symbols import Action, Grammar, NonTerminal, Rules, Symbol, Terminal, describe

if TYPE_CHECKING:
    from .generators import Options
    from .pipeline import Compiled


def format_grammar(grammar: Grammar) -> str:
    """List every rule with its alternatives."""

    def spell(symbol: Symbol) -> str:
        match symbol:
            case NonTerminal(name):
                return f"<{name}>"
            case Action(name):
                return f"[{name}]"
            case _:
                return str(symbol)

    return "\n".join(
        f"{name} ->\n      "
        + "\n    | ".join(" ".join(map(spell, body)) or "epsilon" for body in productions)
        for name, productions in grammar.rules.items()
    )


def format_table(table: ParseTable) -> str:
    """List the FIRST and FOLLOW sets and the rows of a parse table."""
    names = sorted(table.rows)
    width = max(map(len, names))
    lines = ["FIRST sets:"]
    lines += [f"  {name:<{width}} = {_braced(_first(table, name))}" for name in names]
    lines += ["", "FOLLOW sets:"]
    lines += [f"  {name:<{width}} = {_braced(_spelled(table.follow[name]))}" for name in names]
    lines += ["", "Parse table:"]
    for name in names:
        lines += [f"  {name}:", *(f"      {line}" for line in _row(table, name))]
    return "\n".join(lines)


def _first(table: ParseTable, name: str) -> list[str]:
    epsilon = ["epsilon"] if name in table.first.nullable else []
    return _spelled(table.first.sets[name]) + epsilon


def _spelled(lookaheads: Lookaheads) -> list[str]:
    return sorted(map(str, lookaheads))


def _braced(names: Iterable[str]) -> str:
    return f"{{ {', '.join(names) or '(empty)'} }}"


def _row(table: ParseTable, name: str) -> list[str]:
    cells = sorted((str(lookahead), cell) for lookahead, cell in table.rows[name].items())
    return [f"on {lookahead:<24} -> {describe(cell.production)}" for lookahead, cell in cells]


def explain(name: str, compiled: "Compiled") -> str:
    """Follow one nonterminal of the final grammar all the way to the code generated for it."""
    grammar, table, output = compiled.grammar, compiled.table, compiled.output
    if name not in grammar.rules:
        return f"No nonterminal named '{name}'. Available: {', '.join(sorted(grammar.rules))}"
    unused = ["(no entries; this nonterminal is never selected)"]
    sections = {
        "Productions": [f"{name} -> {describe(body)}" for body in grammar.rules[name]],
        "Lookaheads": [
            f"FIRST({name})  = {_braced(_first(table, name))}",
            f"FOLLOW({name}) = {_braced(_spelled(table.follow[name]))}",
        ],
        "Parse-table row (lookahead -> production)": _row(table, name) or unused,
        "Emitted rules": output.rules[name] or unused,
    }
    lines = [f"Explanation of nonterminal '{name}':"]
    for title, content in sections.items():
        lines += ["", f"  {title}:", *(f"    {line}" for line in content)]
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class Health:
    """The size of a grammar, and what looks like a mistake in it."""

    nonterminals: int
    productions: int
    terminals: int
    actions: int
    nullable: list[str]
    unreachable: list[str]
    unproductive: list[str]
    unused_terminals: list[str]
    duplicates: dict[str, list[str]]


def analyze(grammar: Grammar) -> Health:
    """Examine a grammar as its author wrote it, before any pass has changed it."""
    rules = grammar.rules
    used_terminals = {s.name for s in grammar.symbols if isinstance(s, Terminal)}
    duplicates = {
        name: [describe(body) for body, times in Counter(productions).items() if times > 1]
        for name, productions in rules.items()
    }
    return Health(
        nonterminals=len(rules),
        productions=sum(map(len, rules.values())),
        terminals=len(grammar.terminals),
        actions=len(grammar.actions),
        nullable=sorted(compute_first(rules).nullable),
        unreachable=sorted(
            rules.keys() - closure(grammar.references, grammar.start) - {grammar.start}
        ),
        unproductive=sorted(rules.keys() - _productive(rules)),
        unused_terminals=sorted(grammar.terminals.keys() - used_terminals),
        duplicates={name: bodies for name, bodies in duplicates.items() if bodies},
    )


def _productive(rules: Rules) -> set[str]:
    """Return the rules that can derive some finite text."""
    productive: set[str] = set()
    while found := {
        name
        for name, productions in rules.items()
        if name not in productive
        and any(
            all(not isinstance(s, NonTerminal) or s.name in productive for s in body)
            for body in productions
        )
    }:
        productive |= found
    return productive


def format_health(health: Health) -> str:
    """Spell out a health report, with every finding as a warning."""
    lines = [
        "Grammar analysis:",
        f"  size: {health.nonterminals} nonterminals, {health.productions} productions, "
        f"{health.terminals} named terminals, {health.actions} actions",
        f"  nullable nonterminals ({len(health.nullable)}): {', '.join(health.nullable) or 'none'}",
    ]
    findings = {
        "unreachable nonterminals": health.unreachable,
        "unproductive nonterminals": health.unproductive,
        "unused declared terminals": health.unused_terminals,
    }
    warnings = [
        f"  WARNING: {what} ({len(names)}): {', '.join(names)}"
        for what, names in findings.items()
        if names
    ]
    warnings += [
        f"  WARNING: duplicate production in {name}: {body}"
        for name, bodies in health.duplicates.items()
        for body in bodies
    ]
    return "\n".join(lines + (warnings or ["  no issues detected"]))


def debug_document(compiled: "Compiled", health: Health, options: "Options") -> Mapping[str, Any]:
    """Collect everything about a run in a form that can be written as JSON.

    ``analysis`` is about the grammar as written, and the rest is about the final one.
    """
    grammar, table = compiled.grammar, compiled.table
    return {
        "tool": "tablewright",
        "version": version("tablewright"),
        "options": {
            "optimization": options.optimization,
            "q_grammar": options.q_grammar,
            "grammar_name": options.grammar_name,
        },
        "grammar": {name: list(map(describe, bodies)) for name, bodies in grammar.rules.items()},
        "first": {name: _first(table, name) for name in grammar.rules},
        "follow": {name: _spelled(table.follow[name]) for name in grammar.rules},
        "parse_table": {
            name: {str(lookahead): describe(cell.production) for lookahead, cell in row.items()}
            for name, row in table.rows.items()
        },
        "terminal_aliases": compiled.output.aliases,
        "analysis": asdict(health),
    }
