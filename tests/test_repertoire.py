"""Behaviour tests for every instruction in the repertoire catalog.

Values are octal where the card would show octal. Double-word pairs follow the
card notation (Aa+1, Aa) with Aa+1 the most-significant word.
"""

import pytest

from uyk7 import CPU, Memory
from uyk7.cpu import IllegalInstruction
from uyk7.isa import (
    HNO,
    FloatingPointError_,
    disassemble,
    encode_format_i as f1,
    encode_format_ii as f2,
    encode_format_iii as f3,
    encode_format_iv_a as h4,
    encode_format_iv_b as hb,
    pack_halves,
)
from uyk7.repertoire import CATALOG
from uyk7.word import MASK, to_word

TESTED: set[str] = set()


def covers(*mnemonics):
    TESTED.update(mnemonics)


def machine(program, memory=None, a=None, b=None, s=None, size=512):
    cpu = CPU(Memory(size))
    cpu.mem.load(program)
    for address, value in (memory or {}).items():
        cpu.mem.write(address, value)
    for i, v in (a or {}).items():
        cpu.regs.a[i] = v
    for i, v in (b or {}).items():
        cpu.regs.b[i] = v
    for i, v in (s or {}).items():
        cpu.regs.s[i] = v
    return cpu


def run(program, steps=1, **kw):
    cpu = machine(program, **kw)
    cpu.run(steps)
    return cpu


def II(f, f2_, a=0, y=0o100, **kw):
    return f2(f=f, a=a, f2=f2_, y=y, **kw)


A1, A2 = 0o12345670123, 0o07070707070
Y = 0o100


# ===================================================================== Format II logical


def test_or_sc_xor_llp():
    covers("OR", "SC", "XOR", "LLP")
    mem = {Y: 0o00000177777}
    assert run([II(1, 0, a=1)], memory=mem, a={1: 0o17777600000}).regs.a[1] == 0o17777777777
    assert run([II(1, 1, a=1)], memory=mem, a={1: 0o37777777777}).regs.a[1] == 0o37777600000
    assert run([II(1, 3, a=1)], memory=mem, a={1: 0o00000077777}).regs.a[1] == 0o00000100000
    assert run([II(1, 5, a=1)], memory=mem, a={1: 0o00000777700}).regs.a[1] == 0o00000177700


def test_ms_and_rms_selective_substitute():
    covers("MS", "RMS")
    # Aa is the mask; Y bits go into Aa+1 where the mask is 1
    regs = {1: 0o00000000777, 2: 0o11111111111}
    cpu = run([II(1, 2, a=1)], memory={Y: 0o22222222222}, a=dict(regs))
    assert cpu.regs.a[2] == 0o11111111222
    assert cpu.regs.a[1] == 0o00000000777
    cpu = run([II(3, 2, a=1)], memory={Y: 0o22222222222}, a=dict(regs))
    assert cpu.regs.a[2] == 0o11111111222 and cpu.mem.read(Y) == 0o11111111222


def test_alp_nlp_llpn_cnt():
    covers("ALP", "NLP", "LLPN", "CNT")
    mem = {Y: 0o00000000017}
    assert run([II(1, 4, a=1)], memory=mem, a={1: 0o5, 2: 100}).regs.a[2] == 105
    assert run([II(1, 6, a=1)], memory=mem, a={1: 0o5, 2: 100}).regs.a[2] == 95
    cpu = run([II(1, 7, a=1)], memory=mem, a={1: 0o5, 2: 100})
    assert cpu.regs.a[2] == 0o5 and cpu.regs.a[1] == 0o5
    assert run([II(2, 0, a=1)], memory={Y: 0o17}).regs.a[1] == 4


def test_slp_ssum_sdif_ds():
    covers("SLP", "SSUM", "SDIF", "DS")
    regs = {1: 10, 2: 0o16}
    assert run([II(2, 4, a=1)], a=dict(regs)).mem.read(Y) == 10 & 0o16
    cpu = run([II(2, 5, a=1)], a=dict(regs))
    assert cpu.regs.a[2] == 24 and cpu.mem.read(Y) == 24 and cpu.regs.a[1] == 10
    cpu = run([II(2, 6, a=1)], a=dict(regs))
    assert cpu.regs.a[2] == 4 and cpu.mem.read(Y) == 4
    cpu = run([II(2, 7, a=1)], a={1: 0o111, 2: 0o222})
    assert cpu.mem.read(Y) == 0o111 and cpu.mem.read(Y + 1) == 0o222  # Aa -> Y, Aa+1 -> Y+1


def test_replace_logical_family():
    covers("ROR", "RSC", "RXOR", "RALP", "RLP", "RNLP")
    mem = {Y: 0o00000000017}
    cpu = run([II(3, 0, a=1)], memory=dict(mem), a={1: 0o60})
    assert cpu.regs.a[1] == cpu.mem.read(Y) == 0o77
    cpu = run([II(3, 1, a=1)], memory=dict(mem), a={1: 0o77})
    assert cpu.regs.a[1] == cpu.mem.read(Y) == 0o60
    cpu = run([II(3, 3, a=1)], memory=dict(mem), a={1: 0o11})
    assert cpu.regs.a[1] == cpu.mem.read(Y) == 0o06
    cpu = run([II(3, 4, a=1)], memory=dict(mem), a={1: 0o5, 2: 100})
    assert cpu.regs.a[2] == cpu.mem.read(Y) == 105
    cpu = run([II(3, 5, a=1)], memory=dict(mem), a={1: 0o5})
    assert cpu.regs.a[2] == cpu.mem.read(Y) == 0o5
    cpu = run([II(3, 6, a=1)], memory=dict(mem), a={1: 0o5, 2: 100})
    assert cpu.regs.a[2] == cpu.mem.read(Y) == 95


def test_tsf():
    covers("TSF")
    cpu = run([II(3, 7)], memory={Y: 0o5})
    assert cpu.equal and cpu.mem.read(Y) == 0o20000000005
    cpu = run([II(3, 7)], memory={Y: 0o20000000005})
    assert not cpu.equal


def test_xr_and_xrl():
    covers("XR", "XRL")
    remote = f1(0o10, a=3, k=0, y=7)  # LA A3, =7
    cpu = run([II(2, 2), f1(0o10, a=4, k=0, y=1)], steps=2, memory={Y: remote})
    assert cpu.regs.a[3] == 7 and cpu.regs.a[4] == 1  # continues after XR
    lower_half = h4(0o71, a=1, f4=1, b=2)  # HA A1, A2
    cpu = run([II(2, 3)], memory={Y: pack_halves(HNO, lower_half)}, a={1: 3, 2: 4})
    assert cpu.regs.a[1] == 7


# ===================================================================== double precision


def test_dl_da_dan_dc():
    covers("DL", "DA", "DAN", "DC")
    cpu = run([II(5, 0, a=2)], memory={Y: 0o1, Y + 1: 0o2})
    assert cpu.regs.a[2] == 1 and cpu.regs.a[3] == 2
    # {A3:A2} = {0:MASK-1} + {0:2}: low word carries into the high word
    cpu = run([II(5, 1, a=2)], memory={Y: 2, Y + 1: 0}, a={2: 0xFFFF_FFF0, 3: 0})
    assert (cpu.regs.a[3], cpu.regs.a[2]) == (0, 0xFFFF_FFF2)
    cpu = run([II(5, 2, a=2)], memory={Y: 5, Y + 1: 0}, a={2: 12, 3: 0})
    assert (cpu.regs.a[3], cpu.regs.a[2]) == (0, 7)
    cpu = run([II(5, 3, a=2)], memory={Y: 5, Y + 1: 1}, a={2: 5, 3: 1})
    assert cpu.equal
    cpu = run([II(5, 3, a=2)], memory={Y: 5, Y + 1: 1}, a={2: 5, 3: 2})
    assert cpu.greater_or_equal and not cpu.equal


def test_lbmp_simplified():
    covers("LBMP")
    assert run([II(5, 4, a=3)], memory={Y: 0o37700000123}).regs.s[3] == 0o123


# ===================================================================== floating point


def fp(value_mantissa: int, characteristic: int):
    return to_word(characteristic), to_word(value_mantissa)


HALF = 1 << 30  # mantissa 0.5


def test_floating_add_subtract():
    covers("FA", "FAN", "FAR", "FANR")
    # 0.5*2^1 (=1.0) + 0.5*2^0 (=0.5) = 1.5 = 0.75*2^1
    c, m = fp(HALF, 1)
    yc, ym = fp(HALF, 0)
    cpu = run([II(6, 0, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
    assert (cpu.regs.a[2], cpu.regs.a[3]) == (1, 3 << 29)
    cpu = run([II(6, 1, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
    assert (cpu.regs.a[2], cpu.regs.a[3]) == (0, HALF)  # 1.0 - 0.5 = 0.5*2^0
    cpu = run([II(6, 4, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
    assert (cpu.regs.a[2], cpu.regs.a[3]) == (1, 3 << 29)
    cpu = run([II(6, 5, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
    assert (cpu.regs.a[2], cpu.regs.a[3]) == (0, HALF)


def test_floating_multiply_divide():
    covers("FM", "FD", "FMR", "FDR")
    c, m = fp(3 << 29, 2)       # 0.75 * 4 = 3
    yc, ym = fp(HALF, 1)        # 0.5 * 2 = 1
    for f2_ in (2, 6):
        cpu = run([II(6, f2_, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
        assert (cpu.regs.a[2], cpu.regs.a[3]) == (2, 3 << 29)   # 3 * 1 = 3
    for f2_ in (3, 7):
        cpu = run([II(6, f2_, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m})
        assert (cpu.regs.a[2], cpu.regs.a[3]) == (2, 3 << 29)   # 3 / 1 = 3
    # negative result keeps the mantissa ones' complement
    cpu = run([II(6, 2, a=2)], memory={Y: yc, Y + 1: to_word(-HALF)}, a={2: c, 3: m})
    assert cpu.regs.a[3] == to_word(-(3 << 29))


def test_floating_divide_by_zero():
    cpu = machine([II(6, 3, a=2)], memory={Y: 0, Y + 1: 0}, a={2: 1, 3: HALF})
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert issubclass(FloatingPointError_, IllegalInstruction)


def test_floating_round_differs_from_truncate():
    # 1/9 = 0.888..*2^-3, mantissa 1908874353.78: truncation and rounding differ
    yc, ym = fp(9 << 27, 4)  # 9.0 = 0.5625 * 2^4
    c, m = fp(HALF, 1)       # 1.0
    trunc = run([II(6, 3, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m}).regs.a[3]
    rounded = run([II(6, 7, a=2)], memory={Y: yc, Y + 1: ym}, a={2: c, 3: m}).regs.a[3]
    assert rounded == trunc + 1


# ===================================================================== executive / I-O


def test_xs_and_ir_round_trip():
    covers("XS", "IR")
    program = [f2(f=7, a=0, f2=0, sy=0o42)]  # XS =42
    cpu = machine(program)
    cpu.cmr_write(0o154, 0o200)  # class IV ICW: new P
    cpu.mem.write(0o200, f2(f=7, a=0, f2=5))  # IR
    cpu.step()
    assert cpu.mode == "interrupt" and cpu.regs.p == 0o200
    assert cpu.cmr_read(0o156) == 0o42 and cpu.cmr_read(0o157) == 1
    cpu.step()
    assert cpu.mode == "task" and cpu.regs.p == 1


def test_ipi_aei_pei_lim_io():
    covers("IPI", "AEI", "PEI", "LIM", "IO")
    cpu = run([f2(f=7, a=1, f2=0, sy=0o5)])
    assert cpu.ipi_sent == 0o5
    cpu = run([f2(f=7, a=2, f2=1, sy=0o17), f2(f=7, a=2, f2=2, sy=0o3)], steps=2)
    assert cpu.ioc[2].monitor_enable == 0o14
    assert run([f2(f=7, a=1, f2=3, sy=0o777)]).ioc[1].monitor_clock == 0o777
    assert run([II(7, 4, a=3)]).ioc[3].initiated == [Y]


def test_repeat_counts_down_b7_and_steps_index():
    covers("RP")
    # RP 4 (never terminate), +1 per cycle on B1;  NI = LA A0, 100,B1 k3 ... use SA to fill
    program = [f2(f=7, a=4, f2=6, sy=1), f1(0o24, a=2, b=1, y=Y), f1(0o10, a=5, k=0, y=1)]
    cpu = run(program, steps=2, a={2: 0o55}, b={7: 3})
    assert [cpu.mem.read(Y + i) for i in range(4)] == [0o55, 0o55, 0o55, 0]
    assert cpu.regs.b[7] == 0 and cpu.regs.b[1] == 3
    assert cpu.regs.a[5] == 1  # instruction after the repeated one ran


def test_repeat_terminates_on_compare_condition():
    # search: compare A0 with table entries; terminate when CD equal (a=1)
    table = {Y: 5, Y + 1: 9, Y + 2: 7, Y + 3: 9}
    program = [f2(f=7, a=1, f2=6, sy=1), f1(0o44, a=0, b=1, y=Y)]
    cpu = run(program, memory=table, a={0: 7}, b={7: 4})
    assert cpu.equal and cpu.regs.b[1] == 3 and cpu.regs.b[7] == 1


def test_repeat_rejects_non_repeatable():
    cpu = machine([f2(f=7, a=4, f2=6, sy=1), f1(0o11, a=0, y=Y)], b={7: 2})  # LXB: R=N
    with pytest.raises(IllegalInstruction, match="not repeatable"):
        cpu.step()


# ===================================================================== Format I


def test_format_i_loads_and_arithmetic():
    covers("LA", "LXB", "LDIF", "ANA", "AA", "LSUM", "LNA", "LM")
    assert run([f1(0o10, a=1, k=0, y=5)]).regs.a[1] == 5
    cpu = run([f1(0o11, a=1, b=2, y=Y)], memory={Y + 4: 9}, b={2: 4})
    assert cpu.regs.a[1] == 9 and cpu.regs.b[2] == 5
    assert run([f1(0o12, a=1, k=0, y=9)], a={1: 4}).regs.a[2] == 5
    assert run([f1(0o13, a=1, k=0, y=9)], a={1: 4}).regs.a[1] == to_word(-5)
    assert run([f1(0o14, a=1, k=0, y=9)], a={1: 4}).regs.a[1] == 13
    assert run([f1(0o15, a=1, k=0, y=9)], a={1: 4}).regs.a[2] == 13
    assert run([f1(0o16, a=1, k=0, y=9)]).regs.a[1] == to_word(-9)
    assert run([f1(0o17, a=1, k=0, y=0o177766)]).regs.a[1] == 9


def test_overflow_designator_and_jnf_jof():
    covers("JNF", "JOF")
    big = 0o17777777777  # largest positive
    cpu = run([f1(0o14, a=1, k=0, y=1)], a={1: big})
    assert cpu.overflow
    program = [f1(0o14, a=1, k=0, y=1), f3(0o53, a=1, f3=0, y=0o40)]  # AA ; JOF 40
    cpu = run(program, steps=2, a={1: big})
    assert cpu.regs.p == 0o40 and not cpu.overflow
    program = [f1(0o14, a=1, k=0, y=1), f3(0o53, a=0, f3=0, y=0o40)]  # JNF: not taken
    cpu = run(program, steps=2, a={1: 1})
    assert cpu.regs.p == 0o40  # no overflow -> jump
    cpu = run(program, steps=2, a={1: big})
    assert cpu.regs.p == 2 and not cpu.overflow


def test_b_register_instructions():
    covers("LB", "AB", "ANB", "SB")
    assert run([f1(0o20, a=3, k=0, y=7)]).regs.b[3] == 7
    assert run([f1(0o21, a=3, k=0, y=7)], b={3: 0o1600010}).regs.b[3] == 0o1600017
    assert run([f1(0o22, a=3, k=0, y=7)], b={3: 10}).regs.b[3] == 3
    assert run([f1(0o23, a=3, k=3, y=Y)], b={3: 0o1234}).mem.read(Y) == 0o1234


def test_stores():
    covers("SA", "SXB", "SNA", "SM")
    assert run([f1(0o24, a=1, k=1, y=Y)], memory={Y: 0o37777777777},
               a={1: 0o5}).mem.read(Y) == 0o37777600005
    cpu = run([f1(0o25, a=1, b=2, y=Y)], a={1: 6}, b={2: 1})
    assert cpu.mem.read(Y + 1) == 6 and cpu.regs.b[2] == 2
    assert run([f1(0o26, a=1, y=Y)], a={1: 6}).mem.read(Y) == to_word(-6)
    assert run([f1(0o27, a=1, y=Y)], a={1: to_word(-6)}).mem.read(Y) == 6


def test_bit_instructions():
    covers("BZ", "BS", "BC")
    # bit number = a*8 + k: a=1, k=5 -> bit 13
    cpu = run([f1(0o33, a=1, k=5, y=Y)])
    assert cpu.mem.read(Y) == 1 << 13
    cpu = run([f1(0o32, a=1, k=5, y=Y)], memory={Y: MASK})
    assert cpu.mem.read(Y) == MASK & ~(1 << 13)
    assert run([f1(0o42, a=1, k=5, y=Y)], memory={Y: 0}).equal
    assert not run([f1(0o42, a=1, k=5, y=Y)], memory={Y: 1 << 13}).equal
    assert disassemble(f1(0o33, a=1, k=5, y=Y)) == "BS 13, 100"


def test_replace_format_i():
    covers("RA", "RI", "RAN", "RD")
    cpu = run([f1(0o34, a=1, y=Y)], memory={Y: 10}, a={1: 3})
    assert cpu.regs.a[2] == cpu.mem.read(Y) == 13
    cpu = run([f1(0o35, a=1, y=Y)], memory={Y: 10})
    assert cpu.regs.a[1] == cpu.mem.read(Y) == 11
    cpu = run([f1(0o36, a=1, y=Y)], memory={Y: 10}, a={1: 3})
    assert cpu.regs.a[2] == cpu.mem.read(Y) == 7
    cpu = run([f1(0o37, a=1, y=Y)], memory={Y: 10})
    assert cpu.regs.a[1] == cpu.mem.read(Y) == 9


def test_multiply_divide_pair_order():
    covers("M", "D")
    cpu = run([f1(0o40, a=2, k=0, y=3)], a={2: 1 << 30})  # 2^30 * 3
    assert (cpu.regs.a[3], cpu.regs.a[2]) == (0, 3 << 30)
    cpu = run([f1(0o40, a=2, k=0, y=8)], a={2: 1 << 30})  # 2^33: spills into A3
    assert (cpu.regs.a[3], cpu.regs.a[2]) == (2, 0)
    cpu = run([f1(0o41, a=2, k=0, y=10)], a={3: 1, 2: 4})  # (2^32 + 4) / 10
    assert cpu.regs.a[2] == (2**32 + 4) // 10 and cpu.regs.a[3] == (2**32 + 4) % 10


def test_compares():
    covers("CXI", "C", "CL", "CM", "CG")
    cpu = run([f1(0o43, a=1, k=0, y=5)], b={1: 2})
    assert cpu.within_limits and cpu.regs.b[1] == 3
    cpu = run([f1(0o44, a=1, k=0, y=5)], a={1: to_word(-1)})
    assert not cpu.greater_or_equal
    # CL: (Aa+1) > Y >= (Aa)
    assert run([f1(0o45, a=1, k=0, y=5)], a={1: 5, 2: 6}).within_limits
    assert not run([f1(0o45, a=1, k=0, y=6)], a={1: 5, 2: 6}).within_limits
    # CM: compare (Aa+1) to (Aa) AND Y
    assert run([f1(0o46, a=1, k=0, y=0o17)], a={1: 0o5, 2: 0o5}).equal
    # CG: compare |Y - Aa| to Aa+1
    assert run([f1(0o47, a=1, k=0, y=2)], a={1: 9, 2: 7}).equal


def test_control_memory_loads_and_stores():
    covers("LCT", "LCI", "SCT", "SCI")
    cpu = run([f1(0o54, a=0, k=3, y=Y)], memory={Y: 0o77})       # CMR 03 = A3 task
    assert cpu.task_regs.a[3] == 0o77
    cpu = run([f1(0o55, a=1, k=2, y=Y)], memory={Y: 0o66})       # CMR 112 = B2 interrupt
    assert cpu.interrupt_regs.b[2] == 0o66
    cpu = run([f1(0o56, a=2, k=4, y=Y)], s={4: 0o1234})          # CMR 24 = S4 task
    assert cpu.mem.read(Y) == 0o1234
    cpu = machine([f1(0o57, a=0, k=5, y=Y)])
    cpu.interrupt_regs.a[5] = 0o55
    cpu.step()
    assert cpu.mem.read(Y) == 0o55


# ===================================================================== Format III


def test_parity_and_double_zero_jumps():
    covers("JEP", "JOP", "DJZ", "DJNZ")
    j = lambda f3_, **kw: run([f3(0o50, a=1, f3=f3_, y=0o40)], **kw).regs.p  # noqa: E731
    assert j(0, a={1: 0o3, 2: 0o3}) == 0o40   # 2 bits: even
    assert j(1, a={1: 0o7, 2: 0o7}) == 0o40   # 3 bits: odd
    assert j(2, a={1: MASK, 2: MASK}) == 0o40  # -0 pair counts as zero
    assert j(3, a={1: 0, 2: 1}) == 0o40


def test_accumulator_sign_jumps():
    covers("JP", "JN", "JZ", "JNZ")
    j = lambda f3_, v: run([f3(0o51, a=1, f3=f3_, y=0o40)], a={1: v}).regs.p  # noqa: E731
    assert j(0, 5) == 0o40 and j(0, to_word(-5)) == 1
    assert j(1, to_word(-5)) == 0o40
    assert j(2, 0) == 0o40 and j(2, MASK) == 0o40
    assert j(3, 1) == 0o40 and j(3, MASK) == 1


def test_lbj_jbnz_js_jl():
    covers("LBJ", "JBNZ", "JS", "JL")
    cpu = run([f3(0o52, a=2, f3=0, y=0o40)])
    assert cpu.regs.p == 0o40 and cpu.regs.b[2] == 1
    cpu = run([f3(0o52, a=2, f3=1, y=0o40)], b={2: 3})
    assert cpu.regs.p == 0o40 and cpu.regs.b[2] == 2
    assert run([f3(0o52, a=2, f3=1, y=0o40)]).regs.p == 1
    assert run([f3(0o52, a=0, f3=2, b=1, sy=0o40)], b={1: 2}).regs.p == 0o42
    cpu = run([f3(0o52, a=0, f3=3, y=0o40)])
    assert cpu.regs.p == 0o40 and cpu.lower


def test_cd_jumps():
    covers("JNE", "JE", "JG", "JGE", "JLT", "JLE", "JNW", "JW")
    names = ["JNE", "JE", "JG", "JGE", "JLT", "JLE", "JNW", "JW"]

    def taken(a_field, aa, y, within=True):
        cpu = machine([f1(0o44, a=1, k=0, y=y), f3(0o53, a=a_field, f3=1, y=0o40)], a={1: aa})
        cpu.step()
        cpu.within_limits = within
        cpu.step()
        return cpu.regs.p == 0o40

    expected_gt = [True, False, True, True, False, False]
    expected_eq = [False, True, False, True, False, True]
    expected_lt = [True, False, False, False, True, True]
    for a_field in range(6):
        assert taken(a_field, 5, 3) == expected_gt[a_field], names[a_field]
        assert taken(a_field, 3, 3) == expected_eq[a_field], names[a_field]
        assert taken(a_field, 1, 3) == expected_lt[a_field], names[a_field]
    assert taken(6, 0, 0, within=False) and not taken(6, 0, 0, within=True)
    assert taken(7, 0, 0, within=True) and not taken(7, 0, 0, within=False)


def test_return_jump_and_manual_jumps():
    covers("RJ", "RJC", "RJSC", "J", "JC", "JSC")
    cpu = run([f3(0o53, a=0, f3=2, y=0o40)])
    assert cpu.mem.read(0o40) == 1 and cpu.regs.p == 0o41
    assert run([f3(0o53, a=0, f3=3, y=0o40)]).regs.p == 0o40
    # switch-controlled: off -> next instruction, on -> act
    cpu = machine([f3(0o53, a=2, f3=2, y=0o40)])
    cpu.step()
    assert cpu.regs.p == 1
    cpu = machine([f3(0o53, a=2, f3=2, y=0o40)])
    cpu.switches.add(2)
    cpu.step()
    assert cpu.regs.p == 0o41
    cpu = machine([f3(0o53, a=3, f3=3, y=0o40)])
    cpu.switches.add(3)
    cpu.step()
    assert cpu.regs.p == 0o40
    for f3_, target in ((2, 0o41), (3, 0o40)):
        cpu = machine([f3(0o53, a=5, f3=f3_, y=0o40)])
        cpu.switches.add(5)
        cpu.step()
        assert cpu.halted and cpu.stop_reason == "STOP SWITCH" and cpu.regs.p == target
        cpu.restart()
        assert not cpu.halted


def test_return_jump_round_trip_with_indirect():
    # main: RJ 40 ; LA A1,=1   sub at 41: LA A0,=7 ; J *40 (indirect through the saved word)
    ret_word = (0b00 << 30)  # special indirect, c1=0, d = saved P, base S0=0
    program = [f3(0o53, a=0, f3=2, y=0o40), f1(0o10, a=1, k=0, y=1)]
    cpu = machine(program)
    cpu.mem.write(0o41, f1(0o10, a=0, k=0, y=7))
    cpu.mem.write(0o42, f3(0o53, a=0, f3=3, i=1, y=0o40))
    cpu.run(4)
    assert cpu.regs.a[0] == 7 and cpu.regs.a[1] == 1 and cpu.regs.p == 2
    assert ret_word == 0


# ===================================================================== Format IV


def half_program(*halves):
    halves = list(halves) + ([HNO] if len(halves) % 2 else [])
    return [pack_halves(halves[i], halves[i + 1]) for i in range(0, len(halves), 2)]


def test_halfword_sequencing_upper_then_lower():
    program = half_program(h4(0o71, a=1, f4=1, b=2), h4(0o71, a=1, f4=1, b=2))  # HA A1,A2 twice
    cpu = machine(program + [f1(0o10, a=5, k=0, y=1)], a={1: 1, 2: 10})
    cpu.step()
    assert cpu.regs.p == 0 and cpu.lower and cpu.regs.a[1] == 11
    cpu.step()
    assert cpu.regs.p == 1 and not cpu.lower and cpu.regs.a[1] == 21
    cpu.step()
    assert cpu.regs.a[5] == 1
    assert disassemble(program[0]) == "HA A1, A2 ; HA A1, A2"


def test_full_word_instruction_in_lower_half_is_illegal():
    cpu = machine([pack_halves(HNO, 0o12345)])
    cpu.step()
    with pytest.raises(IllegalInstruction):
        cpu.step()


def test_cmr_halfword_moves():
    covers("HSCT", "HSCI", "HLCT", "HLCI")
    cpu = run(half_program(h4(0o60, a=2, f4=1, b=3, i=0)), s={1: 0o123})  # CMR 21 = S1
    assert cpu.regs.a[3] == 0o123
    cpu = machine(half_program(h4(0o60, a=0, f4=4, b=3, i=1)))
    cpu.interrupt_regs.a[4] = 0o44
    cpu.step()
    assert cpu.regs.a[3] == 0o44
    cpu = run(half_program(h4(0o61, a=0, f4=6, b=3, i=0)), a={3: 0o66})
    assert cpu.task_regs.a[6] == 0o66
    cpu = run(half_program(h4(0o61, a=0, f4=6, b=3, i=1)), a={3: 0o66})
    assert cpu.interrupt_regs.a[6] == 0o66


def test_shifts():
    covers("HLC", "HDLC", "HRZ", "HDRZ", "HRS", "HDRS")
    assert run(half_program(hb(0o62, a=1, count=4)), a={1: 0xF000_0001}).regs.a[1] == 0x0000_001F
    cpu = run(half_program(hb(0o63, a=1, count=4)), a={2: 0xF000_0000, 1: 0x0000_0001})
    assert (cpu.regs.a[2], cpu.regs.a[1]) == (0x0000_0000, 0x0000_001F)
    assert run(half_program(hb(0o64, a=1, count=4)), a={1: 0xF000_0000}).regs.a[1] == 0x0F00_0000
    cpu = run(half_program(hb(0o65, a=1, count=4)), a={2: 0x0000_00F0, 1: 0})
    assert (cpu.regs.a[2], cpu.regs.a[1]) == (0x0000_000F, 0x0000_0000)
    assert run(half_program(hb(0o66, a=1, count=4)), a={1: 0xF000_0000}).regs.a[1] == 0xFF00_0000
    cpu = run(half_program(hb(0o67, a=1, count=36)), a={2: 0x8000_0000, 1: 0})
    assert (cpu.regs.a[2], cpu.regs.a[1]) == (MASK, 0xF800_0000)
    # shift count from Bb and from Ab
    assert run(half_program(hb(0o64, a=1, by_b=3)), a={1: 0o100}, b={3: 3}).regs.a[1] == 0o10
    assert run(half_program(hb(0o64, a=1, by_a=3)), a={1: 0o100, 3: 6}).regs.a[1] == 0o1


def test_scale_factor_and_complement():
    covers("HSF", "HDSF", "HCP", "HDCP")
    cpu = run(half_program(h4(0o70, a=1, f4=0, b=4)), a={1: 1})
    assert cpu.regs.a[1] == 1 << 30 and cpu.regs.a[4] == 30
    cpu = run(half_program(h4(0o70, a=1, f4=1, b=4)), a={2: 0, 1: 1})
    assert (cpu.regs.a[2], cpu.regs.a[1]) == (1 << 30, 0) and cpu.regs.a[4] == 62
    assert run(half_program(h4(0o70, a=1, f4=2)), a={1: 5}).regs.a[1] == to_word(-5)
    cpu = run(half_program(h4(0o70, a=1, f4=3)), a={1: 5, 2: 6})
    assert cpu.regs.a[1] == to_word(-5) and cpu.regs.a[2] == to_word(-6)


def test_register_logical_and_arithmetic():
    covers("HOR", "HA", "HAN", "HXOR", "HAND")
    regs = {1: 0o14, 2: 0o12}
    assert run(half_program(h4(0o71, a=1, f4=0, b=2)), a=dict(regs)).regs.a[1] == 0o16
    assert run(half_program(h4(0o71, a=1, f4=1, b=2)), a=dict(regs)).regs.a[1] == 0o26
    assert run(half_program(h4(0o71, a=1, f4=2, b=2)), a=dict(regs)).regs.a[1] == 0o2
    assert run(half_program(h4(0o71, a=1, f4=3, b=2)), a=dict(regs)).regs.a[1] == 0o6
    assert run(half_program(h4(0o71, a=1, f4=5, b=2)), a=dict(regs)).regs.a[1] == 0o10


def test_register_multiply_divide_sqrt():
    covers("HM", "HD", "HRT")
    cpu = run(half_program(h4(0o74, a=2, f4=0, b=5)), a={2: 7, 5: 6})
    assert (cpu.regs.a[3], cpu.regs.a[2]) == (0, 42)
    cpu = run(half_program(h4(0o74, a=2, f4=1, b=5)), a={3: 0, 2: 47, 5: 5})
    assert (cpu.regs.a[2], cpu.regs.a[3]) == (9, 2)
    cpu = run(half_program(h4(0o74, a=2, f4=2, b=5)), a={3: 0, 2: 50})
    assert (cpu.regs.a[5], cpu.regs.a[6]) == (7, 1)


def test_register_moves_and_compares():
    covers("HLB", "HC", "HCL", "HCM", "HCB")
    assert run(half_program(h4(0o74, a=2, f4=3, b=4)), b={4: 0o77}).regs.b[2] == 0o77
    assert disassemble(pack_halves(HNO, HNO)) == "HNO ; HNO"
    assert run(half_program(h4(0o74, a=1, f4=4, b=3)), a={1: 4, 3: 4}).equal
    assert run(half_program(h4(0o74, a=1, f4=5, b=3)), a={1: 4, 2: 9, 3: 4}).within_limits
    assert run(half_program(h4(0o74, a=1, f4=6, b=3)), a={1: 0o6, 2: 0o3, 3: 0o2}).equal
    assert run(half_program(h4(0o74, a=1, f4=7, b=3)), b={1: 5, 3: 5}).equal


def test_clocks_lockout_halt_wait():
    covers("HSIM", "HSTC", "HPI", "HAI", "HALT", "HWFI")
    cpu = machine(half_program(h4(0o77, a=1, f4=0, b=4)))
    cpu.ioc[1].monitor_clock = 0o321
    cpu.step()
    assert cpu.regs.a[4] == 0o321
    cpu = machine([f1(0o10, a=0, k=0, y=1)] + half_program(h4(0o77, a=0, f4=1, b=4)))
    cpu.run(2)
    assert cpu.regs.a[4] == 1  # one instruction completed before HSTC
    assert run(half_program(h4(0o77, f4=4))).asr & (1 << 12)
    cpu = run(half_program(h4(0o77, f4=4), h4(0o77, f4=5)), steps=2)
    assert not cpu.asr & (1 << 12)
    cpu = machine(half_program(h4(0o77, f4=6, i=0)) + [f1(0o10, a=0, k=0, y=3)])
    cpu.run(5)
    assert cpu.halted and cpu.stop_reason == "HALT"
    cpu.restart()
    cpu.run(2)  # lower-half HNO, then LA
    assert cpu.regs.a[0] == 3
    cpu = run(half_program(h4(0o77, f4=6, i=1)))
    assert cpu.halted and cpu.stop_reason == "WAIT"


def test_privilege_enforcement_is_optional():
    program = half_program(h4(0o77, f4=6, i=0))  # HALT is privileged
    cpu = machine(program)
    cpu.enforce_privilege = True
    with pytest.raises(IllegalInstruction, match="privileged"):
        cpu.step()
    cpu = machine(program)
    cpu.enforce_privilege = True
    cpu.enter_interrupt_mode()
    cpu.step()
    assert cpu.stop_reason == "HALT"


# ===================================================================== coverage


def test_every_catalog_instruction_has_a_behaviour_test():
    untested = sorted(e.mnemonic for e in CATALOG if e.mnemonic not in TESTED)
    assert untested == []


def test_console_stop_indicators():
    # HALT lights the 4-Stop; JSC / RJSC light their stop switch; restart clears it
    cpu = run(half_program(h4(0o77, f4=6, i=0)))
    assert cpu.stop_indicator == 4
    cpu.restart()
    assert cpu.stop_indicator is None
    for f3_ in (2, 3):  # RJSC, JSC
        cpu = machine([f3(0o53, a=6, f3=f3_, y=0o40)])
        cpu.switches.add(6)
        cpu.step()
        assert cpu.stop_indicator == 6
        cpu = machine([f3(0o53, a=6, f3=f3_, y=0o40)])  # switch off: no stop, no light
        cpu.step()
        assert not cpu.halted and cpu.stop_indicator is None
