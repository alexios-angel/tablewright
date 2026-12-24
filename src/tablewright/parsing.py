"""Running Lark over an input document, with errors a grammar author can read."""

from lark import Lark, Transformer, Tree
from lark.exceptions import UnexpectedCharacters, UnexpectedEOF, UnexpectedToken, VisitError

from .errors import GrammarError

# What an author types for each of the .gram grammar's terminals. A terminal missing here is shown
# by its Lark name.
_TOKEN_DESCRIPTIONS = {
    "PRODUCES": "'->' or ':'",
    "ASSIGN": "'=' or ':'",
    "COLON": "':'",
    "COMMA": "','",
    "VBAR": "'|'",
    "NAME": "a terminal/nonterminal name",
    "SINGLE_NAME": "a name",
    "ATOM": "a character (a plain char, \\c, \\xNN or \\u{...})",
    "GROUP_ATOM": "a character (a plain char, \\c, \\xNN or \\u{...})",
    "QUANT": "'+' or '*'",
    "STAR": "'*'",
    "PLUS": "'+'",
    "EPSILON": "'epsilon'",
    "EPSILON_AT": "'@'",
    "TEXT": "a quoted string",
    "RANGE": "a [[a-z]] range",
    "LPAR": "'('",
    "RPAR": "')'",
    "DBLQUOTE": "'\"'",
    "LESSTHAN": "'<'",
    "MORETHAN": "'>'",
    "LSQB": "'['",
    "RSQB": "']'",
}


def parse_document(parser: Lark, transformer: Transformer, source: str, filename: str):
    """Parse ``source`` and transform its tree, reporting bad input as a GrammarError."""
    try:
        tree = parser.parse(source)
    except (UnexpectedCharacters, UnexpectedToken, UnexpectedEOF) as error:
        raise GrammarError(_describe(error, source, filename)) from error
    return transform(transformer, tree)


def transform(transformer: Transformer, tree: Tree):
    """Transform a tree, letting a GrammarError through as it was raised."""
    try:
        return transformer.transform(tree)
    except VisitError as error:  # Lark's wrapper around whatever a transformer method raised
        if isinstance(error.orig_exc, GrammarError):
            raise error.orig_exc from None
        raise


def _describe(
    error: UnexpectedCharacters | UnexpectedToken | UnexpectedEOF, source: str, filename: str
) -> str:
    """Say where a document stopped making sense, and what was expected there."""
    if isinstance(error, UnexpectedCharacters):
        unexpected, expected = error.char, error.allowed
    else:
        unexpected, expected = error.token, error.expected
    if unexpected:
        lines = [
            f"syntax error in {filename}:{error.line}:{error.column}",
            error.get_context(source).rstrip("\n"),
            f"unexpected {str(unexpected)!r}",
        ]
    else:  # Lark's tokens for the end of the input are empty.
        lines = [
            f"syntax error in {filename}",
            "unexpected end of input (the grammar ends mid-rule)",
        ]
    # The __ANON terminals that Lark makes up would only confuse.
    names = [name for name in expected if not name.startswith("__")]
    if spellings := sorted({_TOKEN_DESCRIPTIONS.get(name, name) for name in names}):
        lines.append(f"expected one of: {', '.join(spellings)}")
    return "\n".join(lines)
