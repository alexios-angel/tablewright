"""The errors a grammar author can cause, and therefore fix.

The command line prints these as one message. Any other exception is a bug in Tablewright and
keeps its traceback.
"""


class GrammarError(ValueError):
    """A grammar that cannot be read, translated or turned into a parse table."""
