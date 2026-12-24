"""What a generator is given, and what it returns."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Options:
    """Everything about a run besides the grammar itself."""

    namespace: str = "g"
    guard: str = "G_H"
    grammar_name: str = "g"
    optimization: int = 0
    q_grammar: bool = True
    range_lookaheads: bool = False
    generator: str = "cpp_ctll_v2"


@dataclass(frozen=True, slots=True)
class Output:
    """A generated file, and the parts of it that the diagnostics show on their own."""

    text: str
    rules: dict[str, list[str]]  # nonterminal -> the lines that implement it
    aliases: dict[str, str]  # name given to a terminal -> its definition
