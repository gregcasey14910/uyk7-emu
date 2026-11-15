import pytest

from uyk7 import CPU, Memory
from uyk7.basic import BasicError, compile_basic
from uyk7.word import to_int


def run_basic(source: str, steps: int = 20000):
    program = compile_basic(source)
    cpu = CPU(Memory(8192))
    cpu.mem.load(program.words)
    cpu.run(steps)
    assert cpu.stop_reason == "HALT", cpu.stop_reason
    values = {name: to_int(cpu.mem.read(addr)) for name, addr in program.variables.items()}
    printed = [to_int(cpu.mem.read(program.output_address + i))
               for i in range(cpu.regs.b[3] & 0xFFFF)] if program.output_capacity else []
    return cpu, values, printed, program


def test_program_starts_at_zero_and_halts():
    cpu, values, _, program = run_basic("X = 5")
    assert program.listing[0][0] == 0
    assert values == {"X": 5}
    assert cpu.stop_indicator == 4  # HALT light


def test_precedence_parentheses_and_unary_minus():
    _, v, _, _ = run_basic("A = 2 + 3 * 4\nB = (2 + 3) * 4\nC = -A + 20\nD = 7 - 2 - 1")
    assert v == {"A": 14, "B": 20, "C": 6, "D": 4}


def test_division_truncates_toward_zero():
    _, v, _, _ = run_basic("A = 17\nB = A / 5\nC = -A / 5\nD = A / -5")
    assert (v["B"], v["C"], v["D"]) == (3, -3, -3)


def test_large_constants_use_the_constant_pool():
    _, v, _, _ = run_basic("A = 100000 + 1\nB = -2000000000")
    assert v == {"A": 100001, "B": -2000000000}


def test_nested_expression_temporaries():
    _, v, _, _ = run_basic("A = 3\nB = 4\nC = (A + B) * (A - B) - (A * (B + 1))")
    assert v["C"] == (3 + 4) * (3 - 4) - (3 * (4 + 1))


def test_areg_targets_and_operands():
    cpu, v, _, program = run_basic("AReg2 = 9\nAReg3 = AReg2 * 2 + 1\nX = AReg3 - AReg2")
    assert to_int(cpu.regs.a[2]) == 9 and to_int(cpu.regs.a[3]) == 19 and v["X"] == 10
    assert program.work_register not in (2, 3) and program.work_register + 1 not in (2, 3)


def test_work_register_avoids_every_named_areg():
    source = "AReg7 = 1\nAReg6 = 2\nAReg5 = 3\nX = AReg7 + AReg6 + AReg5"
    cpu, v, _, program = run_basic(source)
    assert program.work_register == 3
    assert [to_int(cpu.regs.a[i]) for i in (5, 6, 7)] == [3, 2, 1] and v["X"] == 6


def test_no_free_register_pair_is_an_error():
    source = "\n".join(f"AReg{i} = {i}" for i in range(0, 8, 2))  # 0,2,4,6 used
    with pytest.raises(BasicError, match="free registers"):
        compile_basic(source)


def test_if_then_line_and_then_statement():
    source = """
10 X = 7
20 IF X >= 7 THEN 50
30 Y = 1
40 GOTO 60
50 Y = 2
60 IF X <> 7 THEN Z = 1
70 IF X = 7 THEN W = 3
80 IF X < AReg0 GOTO 100
90 V = 4
100 END
"""
    _, v, _, _ = run_basic(source)
    assert v == {"V": 4, "W": 3, "X": 7, "Y": 2, "Z": 0}


@pytest.mark.parametrize(("op", "x", "taken"), [
    ("=", 5, True), ("=", 4, False), ("<>", 4, True), ("<", 4, True), ("<", 5, False),
    ("<=", 5, True), (">", 6, True), (">", 5, False), (">=", 5, True), (">=", 4, False),
])
def test_every_relational_operator(op, x, taken):
    _, v, _, _ = run_basic(f"X = {x}\nIF X {op} 5 THEN R = 1")
    assert v["R"] == (1 if taken else 0)


def test_for_next_with_positive_and_negative_step_and_print():
    source = """
10 FOR I = 1 TO 5
20 PRINT I * I
30 NEXT I
40 FOR J = 10 TO 1 STEP -3
50 PRINT J
60 NEXT
"""
    _, _, printed, _ = run_basic(source)
    assert printed == [1, 4, 9, 16, 25, 10, 7, 4, 1]


def test_for_loop_on_an_areg():
    cpu, v, _, _ = run_basic("S = 0\nFOR AReg1 = 1 TO 4\nS = S + AReg1\nNEXT AReg1")
    assert v["S"] == 10 and to_int(cpu.regs.a[1]) == 5


def test_nested_gosub_and_return():
    source = """
10 GOSUB 100
20 PRINT X
30 END
100 X = 1
110 GOSUB 200
120 X = X * 10
130 RETURN
200 X = X + 4
210 RETURN
"""
    _, v, printed, _ = run_basic(source)
    assert printed == [50]


def test_colon_statements():
    _, v, _, _ = run_basic("10 REM setup\n20 A = 1 : B = 2 : C = A + B")
    assert v == {"A": 1, "B": 2, "C": 3}


def test_loop_with_goto_counts():
    source = "10 N = 0\n20 N = N + 1\n30 IF N < 100 THEN 20"
    _, v, _, _ = run_basic(source)
    assert v["N"] == 100


@pytest.mark.parametrize(("source", "message"), [
    ("GOTO 99", "undefined line 99"),
    ("NEXT I", "NEXT without FOR"),
    ("FOR I = 1 TO 3", "FOR without NEXT"),
    ("AReg8 = 1", "X = 0-7"),
    ("X = (1 + 2", r"expected '\)'"),
    ("10 X = 1\n10 Y = 2", "duplicate line number"),
    ("X = 1 / 0", "division by zero"),
    ("FOR I = 1 TO 5 STEP J\nNEXT", "STEP must be"),
    ("X = 3000000000", "32-bit"),
])
def test_errors(source, message):
    with pytest.raises(BasicError, match=message):
        compile_basic(source)
