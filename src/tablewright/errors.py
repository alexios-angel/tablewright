"""The errors a grammar author can cause, and therefore fix.

The command line prints these as one message. Any other exception is a bug in Tablewright and
keeps its traceback.
"""


class GrammarError(ValueError):
    """A grammar that cannot be read, translated or turned into a parse table."""


class RegexSyntaxError(GrammarError):
    """A regular expression that cannot be parsed or translated to a grammar."""

    def __init__(self, pattern: str, position: int, message: str) -> None:
        super().__init__(f"{message}\n  /{pattern}/\n   {' ' * position}^")
        self.pattern = pattern
        self.position = position
