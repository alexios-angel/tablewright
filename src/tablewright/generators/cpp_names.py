"""C++ names for the terminals of a grammar."""

from ..symbols import OTHER, AnyTerminal, CharSet, Grammar, Terminal, fresh_name

_PUNCTUATION = {
    "(": "open", ")": "close", "[": "sopen", "]": "sclose", "{": "copen", "}": "cclose",
    "<": "angle_open", ">": "angle_close", ".": "dot", "/": "slash", "\\": "backslash",
    "$": "dolar", "?": "questionmark", ":": "colon", "+": "plus", "*": "star", ",": "comma",
    "|": "pipe", "^": "caret", "-": "minus", "=": "equal_sign", "!": "exclamation_mark",
    '"': "doublequote", "_": "underscore", "@": "at", "#": "hash", "%": "percent",
    "&": "ampersand", "'": "quote", ";": "semicolon", "~": "tilde", "`": "backtick",
    " ": "space",
}  # fmt: skip

# The C++23 keywords, and the integer typedefs that platforms and libraries like to define.
_RESERVED = frozenset(
    """
    alignas alignof and and_eq asm atomic_cancel atomic_commit atomic_noexcept auto bitand bitor
    bool break case catch char char8_t char16_t char32_t class compl concept const consteval
    constexpr constinit const_cast continue co_await co_return co_yield decltype default delete do
    double dynamic_cast else enum explicit export extern false float for friend goto if inline int
    long mutable namespace new noexcept not not_eq nullptr operator or or_eq private protected
    public reflexpr register reinterpret_cast requires return short signed sizeof static
    static_assert static_cast struct switch synchronized template this thread_local throw true try
    typedef typeid typename union unsigned using virtual void volatile wchar_t while xor xor_eq

    uchar schar ushort uint ulong ullong llong uint8_t uint16_t uint32_t uint64_t int8_t int16_t
    int32_t int64_t size_t ssize_t ptrdiff_t intptr_t uintptr_t byte wchar uint128_t int128_t
    """.split()  # noqa: SIM905 - a hundred quoted strings would be no easier to read
)

# A name composed of more parts than fit in this many characters is no help to a reader.
_MAX_COMPOSED_NAME = 60


class TerminalNames:
    """Gives each distinct character set of a grammar one C++ name.

    A set that the grammar declares keeps its name there. Any other is named after what it
    consists of: ``digit__underscore``, ``not_quote``, or ``set_1`` where that would get long.
    """

    def __init__(self, grammar: Grammar, reserved: set[str]) -> None:
        """``reserved`` has the other names in the scope the terminals are declared in."""
        self.grammar = grammar
        self.used: dict[CharSet, str] = {}  # in order of first use
        self._reserved = reserved
        self._unnamed = 0

        declared = [(name, s) for name, s in grammar.terminals.items() if name != OTHER]
        # The first declaration of a set wins.
        self._declared = {charset.chars: name for name, charset in reversed(declared)}
        # The parts a composed name is made of, the largest first.
        self._parts = sorted(
            ((s.chars, name) for name, s in declared if not s.negated and len(s.chars) > 1),
            key=lambda part: (-len(part[0]), part[1]),
        )

    def of(self, symbol: AnyTerminal) -> str:
        """Return the name of a terminal, choosing one the first time it is used."""
        charset = self.grammar.charset(symbol)
        if charset not in self.used:
            base = self._base_name(symbol, charset)
            if base in _RESERVED:
                base = f"terminal_{base}"
            if base in self._reserved:
                base += "_"
            self.used[charset] = fresh_name(base, {*self._reserved, *self.used.values()})
        return self.used[charset]

    def _base_name(self, symbol: AnyTerminal, charset: CharSet) -> str:
        if not charset.negated:
            return self._describe(charset.chars)
        if symbol == Terminal(OTHER):
            return "_others"
        if isinstance(symbol, Terminal):
            return symbol.name
        return "not_" + self._describe(charset.chars)

    def _describe(self, chars: frozenset[str]) -> str:
        if chars in self._declared:
            return self._declared[chars]

        remaining = chars
        parts = {}  # by lowest character
        for members, name in self._parts:
            if members <= remaining:
                parts[min(members)] = name
                remaining -= members
        parts |= {char: _char_name(char) for char in remaining}
        name = "__".join(parts[char] for char in sorted(parts))
        if len(name) <= _MAX_COMPOSED_NAME:
            return name
        self._unnamed += 1
        return f"set_{self._unnamed}"


def _char_name(char: str) -> str:
    if char in _PUNCTUATION:
        return _PUNCTUATION[char]
    if char.isidentifier():
        return char
    if char.isdigit() and f"d{char}".isidentifier():
        return f"d{char}"
    return f"x{ord(char):02x}"
