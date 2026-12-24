"""Grammars and parse tables, spelled out for people and for other tools."""

from collections.abc import Iterable

from .analysis import Lookaheads, ParseTable
from .symbols import Action, Grammar, NonTerminal, Symbol, describe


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
