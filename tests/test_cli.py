#!/usr/bin/env -S uv run pytest
"""The command line."""

import io
import json
import logging
import os
import re
import subprocess
from importlib.metadata import version
from pathlib import Path

import pytest

from tablewright.cli import main, main_cli, parse_args
from tablewright.frontends import FRONTENDS
from tablewright.generators import GENERATORS, Output

HERE = Path(__file__).parent
GRAMMAR = HERE / "list.gram"
HEADER = (HERE / "list.hpp").read_text()
VERSION = version("tablewright")
# Not a conflict in a Q-grammar.
NOT_STRICT = "St -> <Opt>, x\nOpt -> x | epsilon\n"


@pytest.fixture(autouse=True)
def _restore_logging():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)
    logging.captureWarnings(False)


def fail(capsys, *arguments: object) -> str:
    """Run the console script, expect it to fail, and return all it printed."""
    with pytest.raises(SystemExit) as exit_info:
        main_cli(list(map(str, arguments)))
    assert exit_info.value.code
    printed = "".join(capsys.readouterr())
    assert "Traceback" not in printed
    return printed


@pytest.mark.parametrize(
    "names",
    [
        "--fname=my.hpp --namespace=demo --guard=LIST_HPP --grammar-name=list",
        # A command line for Desatomat, as in CTRE's Makefile.
        "--ll --q --generator=cpp_ctll_v2 --cfg:fname=my.hpp --cfg:namespace=demo "
        "--cfg:guard=LIST_HPP --cfg:grammar_name=list",
    ],
)
def test_naming_the_output(names, tmp_path):
    assert main([f"--input={GRAMMAR}", f"--output={tmp_path}/", *names.split()]) == 0
    assert (tmp_path / "my.hpp").read_text() == HEADER


@pytest.mark.parametrize(
    ("file", "header", "identifier", "guard"),
    [
        ("pcre.gram", "pcre.hpp", "pcre", "PCRE_HPP"),
        ("my-lang.v2.gram", "my_lang_v2.hpp", "my_lang_v2", "MY_LANG_V2_HPP"),
        ("9lives.gram", "_9lives.hpp", "_9lives", "_9LIVES_HPP"),
        ("---.gram", "grammar.hpp", "grammar", "GRAMMAR_HPP"),
        ("-", "grammar.hpp", "grammar", "GRAMMAR_HPP"),
    ],
)
def test_names_come_from_the_input_file(file, header, identifier, guard, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path(file).touch()
    args = parse_args([f"--input={file}"])
    assert (str(args.fname), args.namespace, args.grammar_name, args.guard) == (
        header,
        identifier,
        identifier,
        guard,
    )


def test_a_name_that_is_given_is_kept():
    args = parse_args([str(GRAMMAR), "--namespace=mine", "--fname=mine.h"])
    assert (args.namespace, str(args.fname)) == ("mine", "mine.h")
    assert (args.grammar_name, args.guard) == ("list", "LIST_HPP")


def test_standard_input(monkeypatch, tmp_path):
    monkeypatch.setattr("sys.stdin", io.StringIO(GRAMMAR.read_text()))
    names = ["--namespace=demo", "--grammar-name=list", "--guard=LIST_HPP"]
    assert main(["--input=-", f"--output={tmp_path}", *names]) == 0
    assert (tmp_path / "grammar.hpp").read_text() == HEADER


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ([], "required: --input"),
        ([GRAMMAR, f"--input={GRAMMAR}"], "not both"),
        (["--input=missing.gram"], "missing.gram does not exist or cannot be read"),
        ([f"--input={HERE}"], "does not exist or cannot be read"),
        ([GRAMMAR, "--output=missing/directory/"], "nor its parent directory exists"),
        ([GRAMMAR, "--namespace=two words"], "not a valid C++ identifier"),
        ([GRAMMAR, "--generator=java"], "invalid choice: 'java'"),
        ([GRAMMAR, "--lang=yacc"], "invalid choice: 'yacc'"),
    ],
)
def test_wrong_arguments(arguments, message, capsys):
    assert message in fail(capsys, *arguments)


def test_checking_a_grammar_writes_nothing(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("q.gram").write_text(NOT_STRICT)
    assert main(["q.gram", "--check"]) == 0
    assert "Grammar OK: q.gram is a valid Q-grammar" in capsys.readouterr().out
    assert "error: Grammar is not LL(1)" in fail(capsys, "q.gram", "--check", "--strict", "-q")
    assert os.listdir() == ["q.gram"]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"St -> a b\n", "syntax error in bad.gram"),
        (b"St -> <nope>\n", "error: Unknown nonterminal(s): nope"),
        (b"St -> \xff\n", "error: 'utf-8' codec can't decode"),
    ],
)
def test_a_bad_grammar_is_an_error_and_not_a_traceback(
    content, message, tmp_path, monkeypatch, capsys
):
    monkeypatch.chdir(tmp_path)
    Path("bad.gram").write_bytes(content)
    assert message in fail(capsys, "bad.gram")


def test_emitted_eds_is_an_equivalent_grammar(tmp_path, capsys):
    lark = tmp_path / "words.lark"
    lark.write_text('start: WORD ("," WORD)* @done\nWORD: /[a-z]/+\n')
    names = ["-q", "--range-lookaheads", "--namespace=demo", "--grammar-name=demo", "--guard=DEMO"]
    direct, eds, converted = (tmp_path / name for name in ("a.hpp", "words.gram", "b.hpp"))
    assert main(["--lang=lark", str(lark), f"--output={direct}", f"--emit-eds={eds}", *names]) == 0
    assert main([str(eds), f"--output={converted}", *names]) == 0
    assert direct.read_text() == converted.read_text()
    assert "ctll::range<'a','z'>" in direct.read_text()

    capsys.readouterr()
    assert main(["--lang=lark", str(lark), "--check", "--emit-eds=-", "-q"]) == 0
    assert capsys.readouterr().out == eds.read_text()


def test_reports_on_standard_output(capsys):
    assert main([str(GRAMMAR), "--analyze", "--explain=Items"]) == 0
    printed = capsys.readouterr().out
    assert "Grammar analysis:" in printed
    assert "Explanation of nonterminal 'Items'" in printed

    assert main([str(GRAMMAR), "--stats", "--output=/dev/null"]) == 0
    assert "Timing summary:" in capsys.readouterr().out

    assert main(["--syntax"]) == 0
    assert "GRAM SYNTAX" in capsys.readouterr().out.upper()

    with pytest.raises(SystemExit, match="0"):
        main(["--version"])
    assert capsys.readouterr().out == f"{VERSION}\n"


def test_reports_in_files(tmp_path):
    stages, document, log = (tmp_path / name for name in ("stages", "debug.json", "run.log"))
    files = [f"--dump-stages={stages}", f"--debug-json={document}", f"--log-file={log}"]
    assert main([str(GRAMMAR), f"--output={tmp_path}", "-O1", *files]) == 0
    assert sorted(os.listdir(stages)) == [
        "1-original.gram.txt",
        "2-no-left-recursion.gram.txt",
        "3-factored.gram.txt",
        "4-other-resolved.gram.txt",
        "5-classes-inlined.gram.txt",
        "6-optimized.gram.txt",
        "7-parse-table.txt",
        "8-output.txt",
    ]
    assert (stages / "8-output.txt").read_text() == (tmp_path / "list.hpp").read_text()
    assert json.loads(document.read_text())["version"] == VERSION
    assert re.search(r"^\d{4}-\d\d-\d\d .* INFO +Wrote .*list.hpp$", log.read_text(), re.MULTILINE)


def test_log_levels(tmp_path, capsys):
    (tmp_path / "ab.gram").write_text("St -> a, b | a, c\n")
    shown = []
    for level in ("--quiet", "--log=info", "--verbose", "--trace"):
        assert main([str(tmp_path / "ab.gram"), "--check", level]) == 0
        printed = capsys.readouterr().out
        texts = ("Left factoring", "St_a ->", "INFO: ", "factor: St")
        shown.append([text in printed for text in texts])
    assert shown == [
        [False, False, False, False],
        [True, False, False, False],
        [True, True, True, False],
        [True, True, True, True],
    ]


def test_a_language_and_a_generator_only_have_to_be_listed(monkeypatch, tmp_path):
    def states(grammar, table, options):
        return Output("\n".join(grammar.rules), {name: [] for name in grammar.rules}, {})

    monkeypatch.setitem(FRONTENDS, "words", lambda source, filename: f'St -> "{source}"')
    monkeypatch.setitem(GENERATORS, "states", states)
    (tmp_path / "hello.txt").write_text("hello")
    files = [str(tmp_path / "hello.txt"), f"--output={tmp_path / 'states.txt'}"]
    assert main(["--lang=words", "--generator=states", *files]) == 0
    assert (tmp_path / "states.txt").read_text() == "St"


@pytest.mark.parametrize(
    "command", [["tablewright"], ["desatomat"], ["python", "-m", "tablewright"]]
)
def test_the_installed_commands(command):
    arguments = [GRAMMAR, "--output=/dev/stdout", "-q", "--namespace=demo"]
    finished = subprocess.run([*command, *arguments], capture_output=True, text=True, check=True)
    assert (finished.stdout, finished.stderr) == (HEADER, "")
