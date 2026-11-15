"""BASIC strings: A$ / $A variables, literals, functions, comparison, text PRINT."""

import pytest

from uyk7 import CPU, Memory
from uyk7.basic import BasicError, compile_basic, read_string
from uyk7.word import to_int


def run(source: str, steps: int = 1_000_000):
    program = compile_basic(source)
    cpu = CPU(Memory(8192))
    cpu.mem.load(program.words)
    cpu.run(steps)
    assert cpu.stop_reason == "HALT", cpu.stop_reason
    numbers = {name: to_int(cpu.mem.read(a)) for name, a in program.variables.items()}
    strings = {name: read_string(cpu.mem.read, a) for name, a in program.string_variables.items()}
    lines = program.output_text(cpu.mem.read).splitlines()
    return cpu, numbers, strings, lines, program


def test_assignment_both_spellings_and_concatenation():
    _, _, strings, lines, _ = run(
        '10 A$ = "HELLO"\n'
        '20 $B = "WORLD"\n'
        '30 C$ = A$ + ", " + B$ + "!"\n'
        '40 PRINT C$\n'
    )
    assert lines == ["HELLO, WORLD!"]
    assert strings == {"A$": "HELLO", "B$": "WORLD", "C$": "HELLO, WORLD!"}


def test_strings_are_packed_four_characters_per_word():
    cpu, _, _, _, program = run('A$ = "ABCDE"')
    base = program.string_variables["A$"]
    assert cpu.mem.read(base) == 5
    assert cpu.mem.read(base + 1) == (ord("A") << 24) | (ord("B") << 16) | (ord("C") << 8) | ord("D")
    assert cpu.mem.read(base + 2) >> 24 == ord("E")


def test_print_separators_and_numbers():
    _, _, _, lines, _ = run('PRINT "N="; -42; "!", 7\nPRINT "A";\nPRINT "B"\nPRINT')
    assert lines == ["N=-42!\t7", "AB", ""]


def test_string_functions():
    _, numbers, _, lines, _ = run(
        '10 S$ = "ABCDEFGH"\n'
        '20 PRINT LEFT$(S$, 3); "|"; RIGHT$(S$, 2); "|"; MID$(S$, 3, 4); "|"; MID$(S$, 6)\n'
        '30 L = LEN(S$) : A = ASC("Z") : E = ASC("")\n'
        '40 PRINT CHR$(72) + CHR$(73); STR$(-305)\n'
        '50 V = VAL("  12") : W = VAL("-99X") : X = VAL("")\n'
    )
    assert lines == ["ABC|GH|CDEF|FGH", "HI-305"]
    assert (numbers["L"], numbers["A"], numbers["E"]) == (8, 90, 0)
    assert (numbers["V"], numbers["W"], numbers["X"]) == (0, -99, 0)  # VAL stops at a non-digit


def test_string_function_clamping():
    _, _, _, lines, _ = run(
        'S$ = "ABC"\n'
        'PRINT LEFT$(S$, 10); "|"; RIGHT$(S$, 5); "|"; MID$(S$, 3, 9); "|"; MID$(S$, 9); "|"\n'
    )
    assert lines == ["ABC|ABC|C||"]


def test_strings_are_limited_to_32_characters():
    _, _, strings, _, _ = run('A$ = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"\nB$ = A$ + A$')
    assert strings["B$"] == ("ABCDEFGHIJKLMNOPQRSTUVWXYZ" * 2)[:32]


def test_self_append_in_a_loop():
    _, _, strings, _, _ = run('A$ = "X"\nFOR I = 1 TO 4\nA$ = A$ + "-"\nNEXT I')
    assert strings["A$"] == "X----"


@pytest.mark.parametrize(("a", "op", "b", "taken"), [
    ("ABC", "=", "ABC", True), ("ABC", "<>", "ABD", True), ("ABC", "<", "ABD", True),
    ("AB", "<", "ABC", True), ("B", ">", "ABC", True), ("ABC", ">=", "ABC", True),
    ("ABC", "<=", "AB", False), ("", "<", "A", True), ("ABC", "=", "ABD", False),
])
def test_string_comparisons(a, op, b, taken):
    _, numbers, _, _, _ = run(f'A$ = "{a}"\nIF A$ {op} "{b}" THEN R = 1')
    assert numbers["R"] == (1 if taken else 0)


def test_quote_escape_and_lowercase():
    _, _, _, lines, _ = run('PRINT "say ""hi"""')
    assert lines == ['say "hi"']


def test_numbers_print_as_decimal_text():
    _, _, _, lines, _ = run("PRINT 0\nPRINT -1\nPRINT 2147483647\nPRINT -2147483647")
    assert lines == ["0", "-1", "2147483647", "-2147483647"]


def test_fibonacci_program_output():
    _, _, _, lines, _ = run(open("programs/fibonacci.bas").read())
    assert len(lines) == 25 and lines[:6] == ["0", "1", "1", "2", "3", "5"]
    assert lines[-1] == "46368"


def test_only_used_runtime_routines_are_included():
    assert compile_basic("X = 1").routines == []
    assert set(compile_basic('A$ = "Q"').routines) == {"COPY", "GETC", "PUTC"}


@pytest.mark.parametrize(("source", "message"), [
    ('A$ = 5', "needs a string"),
    ('X = "A"', "needs a number"),
    ('A$ = "A" - "B"', "does not work on strings"),
    ('IF A$ = 1 THEN 10\n10 END', "compares a string with a number"),
    ('X = LEN(5)', "needs a string"),
    ('A$ = LEFT$("ABC")', "takes 2"),
    ('A$ = "' + "X" * 33 + '"', "longer than 32"),
    ('INPUT X', "not supported"),
    ('FOR A$ = 1 TO 2\nNEXT', "numeric variable"),
])
def test_string_errors(source, message):
    with pytest.raises(BasicError, match=message):
        compile_basic(source)
