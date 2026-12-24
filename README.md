# Tablewright

Tablewright is a `(q)LL(1)` parser-generator that turns a compact, human-readable
grammar into the C++ header that drives **CTLL**, the compile-time LL parser at
the heart of Hana Dusíková's
[Compile-Time Regular Expressions](https://github.com/hanickadot/compile-time-regular-expressions)
(CTRE) library.

It is an independent, open-source re-implementation of Hana's closed-source
**Desatomat** tool and its Extended Desátomatu syntax, built by
reverse-engineering the input/output format from CTRE's published headers. It
aims to be a drop-in replacement: it covers the features CTRE's own grammar uses
and produces the same shape of `rule(...)` table CTLL consumes.

> **Attribution.** The grammar format and the original Desatomat tool are Hana
> Dusíková's work. Desatomat is closed source and runs publicly at
> [desatomat.cz](https://www.desatomat.cz/?lang=desatomat&langui=en); see
> [CTRE issue #37](https://github.com/hanickadot/compile-time-regular-expressions/issues/37).
> Tablewright is not derived from Hana's source and is not affiliated with or
> endorsed by her — any differences from the original Desatomat are mine.

## What it does

Given a grammar — in the native `.gram` (EDS) dialect, or in
[ISO EBNF, W3C EBNF, Lark or ANTLR v4](#ebnf-w3c-ebnf-lark-and-antlr-input) — Tablewright
emits a C++ header full of overloaded `rule` functions. CTLL runs a pushdown
automaton entirely at compile time, selecting productions by overload
resolution over rules shaped like:

```cpp
static constexpr auto rule(State, ctll::term<'c'>) -> ctll::push<...>;
```

External dialects are first lowered to the EDS intermediate (inspectable
with [`--emit-eds`](#inspecting-and-debugging-a-grammar)); from there one
pipeline parses the grammar, verifies that every name is defined, rewrites left
recursion, factors out shared beginnings, optionally optimizes, computes
FIRST/FOLLOW and the `(q)LL(1)` parse table, and renders the CTLL header.

## Setup

Tablewright is a [uv](https://docs.astral.sh/uv/) project. This installs the
`tablewright` command, and `desatomat` as another name for it:

```bash
uv tool install git+https://github.com/alexios-angel/tablewright
```

It also runs without being installed:

```bash
uvx --from git+https://github.com/alexios-angel/tablewright tablewright --input=pcre.gram
uv run tablewright --input=pcre.gram                            # in a clone of this repository
uv run --project ../tablewright tablewright --input=pcre.gram   # next to one, as in a Makefile
```

Tablewright needs Python 3.12 or newer, which uv fetches if it is missing. Its only
dependency is the [lark](https://github.com/lark-parser/lark) parser.

## Usage

In the common case, only the input and output are needed. The C++ namespace,
header guard, output filename, and grammar-struct name are all derived from the
input filename (`pcre.gram` → namespace `pcre`, guard `PCRE_HPP`, file
`pcre.hpp`, struct `pcre`):

```bash
tablewright --input=pcre.gram --output=include/
```

Print the generated header straight to stdout:

```bash
tablewright --input=pcre.gram --output=/dev/stdout -q
```

Override any of the derived names and turn on optimization:

```bash
tablewright --input=pcre.gram --output=include/ \
    --namespace=ctre --guard=CTRE__PCRE__HPP --grammar-name=pcre -O3
```

Validate a grammar without writing anything (handy while iterating); it exits
nonzero if the grammar is invalid:

```bash
tablewright --check --input=pcre.gram
```

From Python, `generate` does what the command does, on strings:

```python
from tablewright import Options, generate

header = generate('St -> "ab", <St> | epsilon\n', Options(namespace="demo", grammar_name="ab"))
```

### EBNF, W3C EBNF, Lark and ANTLR input

Use `--lang` to select the input frontend. The native Extended Desatomat
syntax remains the default (`eds`):

```bash
tablewright --lang=ebnf --input=grammar.ebnf --output=include/
tablewright --lang=w3c  --input=grammar.txt  --output=include/
tablewright --lang=lark --input=grammar.lark --output=include/
tablewright --lang=antlr --input=grammar.g4 --output=include/

# inspect (or keep) the EDS intermediate; --check skips the C++ output
tablewright --lang=lark --input=grammar.lark --emit-eds=grammar.gram --check
```

Every frontend shares one lowering path — **dialect → EDS → C++** — and one
AST, so `--emit-eds` always shows exactly the grammar the rest of the
pipeline compiles, and the emitted file re-parses as a native `.gram`.

#### ISO and W3C EBNF

* `--lang=ebnf` — ISO/IEC 14977 style: `name = expression ;` rules (`::=`
  and `:` assignment and a `.` terminator are accepted as common
  variants), `,` concatenation, `|` alternation, `[x]` optional, `{x}`
  repetition, `(x)` grouping, `n * x` repetition factors, the `x - y`
  exception, quoted literals, `(* comments *)` and `epsilon`/`empty`;
  postfix `? * +` remain as extensions.
* `--lang=w3c` — the W3C notation used by the XML specification:
  terminator-less `Name ::= expression` rules (parsed with Earley — where
  one rule ends is only decidable from the following `::=`),
  juxtaposition for sequence, character classes `[a-z#xB7]` / `[^...]`,
  `#xNN` code-point references, postfix `? * +`, the `A - B` exception,
  and both `/* */` and `(* *)` comments. W3C strings are literal — the
  dialect has no escape mechanism; use `#xNN` references.

An exception `x - y` is translatable exactly when both operands denote
character sets — classes, single characters, or references to rules that
reduce to them (the XML spec's `Char - '-'` idiom works); the set
difference is computed during conversion, and anything else is rejected
with an explanation rather than mistranslated.

#### Lark

The Lark frontend parses complete grammar documents with Tablewright's
own **derived Lark grammar** (Lark parsing Lark): a vendored derivative of
the official `lark.lark` specification, extended with a second layer that
spells out the *regex* language as grammar rules. At the document level a
regex stays one token — its extent is lexical, and `%ignore` must never
reach inside a pattern — and the token's body is then parsed with the
regex layer (Earley, every character significant) into the same AST the
rest of the frontend lowers.

The frontend accepts parser rules with quoted literals (the
case-insensitive `"..."i` form included), `".."` literal ranges, grouping,
alternation, multiline alternatives, aliases, priorities, rule modifiers
(`?rule`, `!rule`), `?`/`*`/`+` and counted `~ n` / `~ n..m` repetition.
The regex layer understands the language-defining core of the Python/Lark
regex dialect: literals, `.`, character classes (ranges, negation,
`\d \w \s`), `\xNN`/`\uNNNN`/`\UNNNNNNNN` escapes, groups (plain,
`(?:...)`, `(?P<name>...)`), alternation, `? * +` and `{n}`/`{n,}`/`{n,m}`
repetition, and the `i`, `s` and `x` flags. Constructs that select match
*positions* rather than characters — anchors, word boundaries,
lookarounds, backreferences, possessive quantifiers — cannot be expressed
by a grammar rule and are rejected with a pointed error.

A terminal whose language is one character out of a set (`DIGIT: /[0-9]/`,
`SIGN: "+" | "-"`) stays a terminal — an EDS set. Any multi-character
terminal (`WORD: /[a-z]+/`, `ARROW: "->"`, `INT: DIGIT+`) is lowered into
EDS *rules* and recognized character by character by the grammar itself.
Mind the semantics: CTLL has no separate lexer, so there is no
longest-match tokenization — where a real lexer would disambiguate
overlapping tokens, the grammar must be `(q)LL(1)` at the character level,
and any conflict surfaces when the parse table is built. `%import` and
`%declare` are parsed as Lark syntax; `%ignore` cannot be honored (there
is no token stream to filter) and says so with a warning — weave optional
whitespace into the rules instead.

#### ANTLR v4

`--lang=antlr` reads ANTLR v4 grammars with Tablewright's own document
grammar, derived from the official `ANTLRv4Parser.g4`/`ANTLRv4Lexer.g4`
specifications and narrowed to the translatable subset: parser rules,
lexer rules and `fragment`s, `'literals'`, `'a'..'z'` ranges, `[a-z]`
character sets, the `~` complement, `.` (any character), grouping,
alternation, `? * +` (non-greedy markers accepted — they never change the
language), labels (`x=`, `+=`, `# AltLabel` — stripped), `EOF` (implicit
in a CTLL grammar, dropped), `options`/`@header`-style sections
(ignored), and `tokens {...}` declarations (an error if referenced —
there is no external lexer to supply them). Lexer terminals classify
exactly like Lark's: one-character sets stay EDS terminals, everything
else becomes character-level rules, with the same no-lexer caveats.

What cannot be translated is rejected with an explanation rather than
mistranslated: semantic predicates `{...}?`, rule
arguments/`returns`/`locals`, `import`, `\p{...}` classes, and lexer modes
(`mode`/`pushMode`/`popMode`/`more`). Embedded `{...}` code actions are
dropped with a warning (they cannot run at compile time but do not
change the language) — except that a block holding one bare identifier,
`{push_pair}`, is read as a Tablewright semantic action. `-> skip`,
`-> channel(...)` and `-> type(...)` commands are parsed and dropped
with a warning, like Lark's `%ignore`.

#### Semantic actions

Every dialect can attach EDS-style semantic actions — the named hooks
CTLL pushes onto its stack, positional within a rule body:

| Dialect | Spelling | Example |
| ------- | -------- | ------- |
| EDS | `[name]` | `pair -> <key>, :, [push_pair], <value>` |
| Lark | `@name` (a Tablewright extension) | `pair: key ":" @push_pair value` |
| ISO / W3C EBNF | `?name?` (ISO's special sequence, no inner spaces) | `pair = key, ":", ?push_pair?, value;` |
| ANTLR v4 | `{name}` (a code block holding one bare identifier) | `pair : key ':' {push_pair} value ;` |

Action names surface as struct names in the generated C++, so they are
validated (two or more characters, leading letter, no reserved words)
rather than renamed. Official Lark tools do not know `@`, and a spaced
`? name ?` special sequence is not recognized — write `?name?`.

## The `.gram` grammar dialect

A grammar is a sequence of **terminal (set) definitions** and **rules**. Run
`tablewright --syntax` for this reference at any time.

### Terminal sets

```
name = {a, b, c}        a positive set: matches a, b or c
name = a, b, c          braces are optional
name : a, b, c          ':' works the same as '='
name = sigma - {a, b}   a negative set: matches any character except a, b
```

### Rules

```
A -> <B>, x, [act] | epsilon
A : <B>, x, [act] | epsilon      ':' works the same as '->'
```

| Token       | Meaning                                                          |
| ----------- | ---------------------------------------------------------------- |
| `<B>`       | reference to nonterminal `B` (nonterminal names must be 2+ chars) |
| `x`         | a single literal character (an *atom*)                           |
| `"abc"`     | a string literal (expands to atoms `a`, `b`, `c`)                |
| `[[a-z]]`   | a regex-style range (expands to a set; a leading `^` negates: `[[^abc]]`) |
| `(X Y)`     | a grouping; items separated by commas or whitespace              |
| `X+` `X*`   | one-or-more / zero-or-more of an atom, string, range, terminal, `<nonterminal>` or group |
| `[act]`     | a semantic action named `act`                                    |
| &#124;      | the vertical bar; separates alternatives                         |
| `,`         | separates the symbols of one alternative                         |
| `epsilon`   | (or `@`) the empty production                                    |
| `other`     | any character that the alternatives beside it do not spell out; the whole grammar shares one such set |

A `#` starts a comment to end of line. Escapes (`\n`, `\xNN`,
`\u{H..H}`, `\c` for any literal character) work in atoms, set members,
strings and ranges alike — `tablewright --syntax` prints the full rules.

Because `:` can introduce either a set or a rule, a bare `name : a, b, c`
(only atoms) is read as a **set**. To write a rule with `:`, give it a
rule-shaped body — a `<nonterminal>`, a `"string"`, a `[[range]]`, or a `|`
alternation — or simply use `->`.

### Example

```
digit  = {0,1,2,3,4,5,6,7,8,9}
number -> digit, <number_tail>
number_tail -> digit, <number_tail> | epsilon
```

## Parser model

By default Tablewright accepts a **Q-grammar**, like the original Desatomat's
`--q` mode: where one alternative could take the next character and another could
match nothing, the parser takes the character. Pass `--no-q` (or `--strict`) to
require a classic `LL(1)` grammar, in which that is a conflict. (`--ll` is accepted
for Desatomat compatibility and does nothing.)

Left recursion and shared beginnings are not conflicts. `sum -> <sum>, \+, n | n` is
rewritten as right recursion, also when the recursion goes through other rules,
and `St -> a, b | a, c` gets a helper rule for what follows the `a`. Only left
recursion behind an action or a part that can be empty is refused, since a
parser could go round in it without ever reading a character.

What remains is a conflict if two alternatives can begin with the same character,
under whatever name: `[[a-m]]` and `[[k-z]]` share `klm`. The one exception, in a
Q-grammar, is a character that is spelled out next to a negative set that merely
includes it: in `"ca" | [[^ab]]`, a `c` starts the string. The error names both
alternatives and the characters they compete for.

## Optimization

The `-O0`..`-O3` flags trade generation effort for a smaller table, in the
spirit of a C++ compiler's optimization levels. Every level preserves the
recognized language and the chosen parser model.

| Level | Effect                                                       |
| ----- | ------------------------------------------------------------ |
| `-O0` | No optimization (default)                                    |
| `-O1` | Merge structurally identical nonterminals                    |
| `-O2` | `-O1` + inline single-use nonterminals                       |
| `-O3` | `-O2` + inline single-production nonterminals                |

Because each distinct `rule` overload adds to the set the compiler resolves per
input character, these state-reducing passes are the most effective lever on
compile time; on CTRE's PCRE grammar, `-O3` compiles its parser noticeably
faster than `-O0`.

`--range-lookaheads` is a separate, opt-in transform: a wide positive lookahead
set is split into contiguous spans, each emitted as a `ctll::range<lo,hi>`
(two ordered comparisons) instead of a single wide `ctll::set` (one comparison
per member). It is language-preserving and verified against CTRE's full test
suite, and it sharply cuts the number of compile-time character comparisons.
Note the trade-off: it replaces one rule with several, enlarging the overload
set, and for the CTLL/GCC target that overload cost tends to outweigh the
comparison saving — so it is **off by default** and most interesting for other
back ends, very large alphabets, or compilers where set-membership cost
dominates.

## Inspecting and debugging a grammar

Tablewright has a number of tools for understanding what it does with a grammar:

| Option              | Description                                                                                               |
| ------------------- | -------------------------------------------------------------------------------------------------------- |
| `--check` `--validate` | Validate the grammar (parse, undefined symbols, `(q)LL(1)` conflicts) and report problems without writing output; exits nonzero if invalid |
| `--syntax`          | Print a quick reference for the `.gram` dialect and exit                                                  |
| `--analyze`         | Print a health report on the grammar as written (nullable, unreachable, unproductive, unused terminals, duplicate productions) before generating |
| `--explain NT`      | Explain a single nonterminal — its productions, FIRST/FOLLOW, parse-table row and emitted rules — and exit without writing output |
| `--dump-stages DIR` | Write the grammar after every stage, the parse table and the output to numbered text files in DIR          |
| `--debug-json PATH` | Write machine-readable diagnostics (FIRST, FOLLOW, parse table, terminal aliases, analysis) to a JSON file for tooling or diffing |
| `--emit-eds PATH`   | Write the normalized EDS intermediate (the `--lang=lark`/`ebnf` conversion result) to a file, or `-` for stdout                  |
| `--stats`           | Print a per-stage timing summary when finished                                                           |

When a grammar is malformed, Tablewright reports the offending line and column
with a caret and a plain-language list of what it expected there, rather than
raw parser internals.

## All options

| Option                 | Description                                                                                                |
| ---------------------- | -------------------------------------------------------------------------------------------------------- |
| `--input`              | Input grammar file. Use `--input=-` to read from stdin                                                    |
| `--lang`               | Input syntax: `eds` (default), `ebnf` (ISO 14977), `w3c` (XML-spec EBNF), `lark`, or `antlr` (ANTLR v4)   |
| `--emit-eds PATH`      | Write the normalized EDS intermediate grammar to PATH (`-` for stdout); with `--lang=lark`/`ebnf` this is the converted grammar. Combine with `--check` to convert without generating C++ |
| `--output`             | Output directory, or a file path to write directly. Default directory is the current directory            |
| `--fname` `--cfg:fname`| Output filename (default: derived from the input filename, e.g. `pcre.gram` → `pcre.hpp`)                 |
| `--namespace` `--cfg:namespace` | C++ namespace to put the grammar in (default: derived from the input filename)                   |
| `--guard` `--cfg:guard`| C++ header guard, used as `#ifndef GUARD #define GUARD` (default: derived from the input filename)         |
| `--grammar-name` `--cfg:grammar_name` | C++ grammar struct name (default: derived from the input filename)                         |
| `--q`                  | Generate a Q-grammar (default)                                                                            |
| `--no-q` `--strict`    | Require classic `LL(1)` instead of a Q-grammar                                                            |
| `--ll`                 | Accepted for Desatomat compatibility; a no-op                                                             |
| `-O0` … `-O3`          | Optimization level (see [Optimization](#optimization))                                                    |
| `--range-lookaheads`   | Emit contiguous lookahead spans as `ctll::range<lo,hi>` instead of one wide `ctll::set`                   |
| `--generator`          | Code generator to use (default and only built-in: `cpp_ctll_v2`)                                          |
| `--quiet` `-q`         | Only log errors                                                                                           |
| `--verbose`            | Also log what every stage produces: the grammar after each pass, FIRST/FOLLOW and the parse table         |
| `--trace`              | Also log every single rewrite: helper rules, factoring, merging and inlining                              |
| `--log LEVEL` `-l`     | Explicitly set the log level (`trace`, `debug`, `info`, `warn`, `error`, `critical`)                      |
| `--log-file PATH`      | Also write a full timestamped log to this file                                                            |
| `--version` `-v`       | Print version and exit                                                                                    |

Beyond parity, Tablewright adds the ISO-EBNF, W3C-EBNF, Lark and
ANTLR v4 input frontends (with their own regex-to-grammar engine, semantic-action
spellings and the `--emit-eds` intermediate), the `:` operator
equivalences, regex-style `[[a-z]]` / `[[^a-z]]` ranges, grouping and
`+`/`*` repetition, optional set braces, optimization levels, the
inspection and validation tooling above, filename-derived defaults, and
friendly error reporting.

## Development

```bash
uv sync                    # set up .venv with the development tools
uv run pytest              # the tests
uv run ruff format         # and: uv run ruff check, uv run ty check
uv version --bump minor    # the version is only in pyproject.toml
uv build                   # wheel and sdist, in dist/
```

A grammar passes through the package from top to bottom:

| Module in `src/tablewright` | Contents |
| --------------------------- | -------- |
| `cli.py`, `pipeline.py`   | the command line, and the sequence of stages it shares with `generate` |
| `frontends/`              | the EBNF, Lark and ANTLR readers: a `.lark` grammar and a transformer each, with common `nodes.py`, `regex.py` and `lowering.py` |
| `gramparse.py`, `eds.lark` | the native `.gram` dialect: text to `Grammar` |
| `transforms.py`, `optimize.py` | the passes every grammar needs, and those behind `-O1` to `-O3` |
| `analysis.py`             | FIRST/FOLLOW, conflicts and the `(q)LL(1)` parse table |
| `generators/`             | the parse table as CTLL C++, and the names in it |
| `report.py`               | `--explain`, `--analyze`, `--dump-stages` and `--debug-json` |
| `symbols.py`, `chartools.py`, `parsing.py`, `logutil.py`, `errors.py` | what they share: the data model, characters and escapes, running Lark, logging, errors |

To extend it, write a function and list it; the command line offers whatever is listed:

* **an input language**: source text and filename to EDS text, in `FRONTENDS`
  (`frontends/__init__.py` has the steps);
* **an output format**: `Grammar`, `ParseTable` and `Options` to `Output`, in `GENERATORS`
  (`generators/__init__.py`);
* **a pass**: `Grammar` to an equivalent `Grammar`, in `NORMALIZATION` (`pipeline.py`).

The tests run generated parsers in `tests/ctll.py`, a small CTLL in Python, and compare it with
what `clang++` and `g++` select where those are installed.
