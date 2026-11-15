import pytest

from uyk7 import CPU, Memory
from uyk7.cpu import IllegalInstruction
from uyk7.isa import (
    decode,
    disassemble,
    effective_address,
    encode_format_i,
    encode_format_ii,
)
from uyk7.repertoire import CATALOG
from uyk7.word import MASK, add, sub, to_word


def run_one(word: int, setup=None, size: int = 256) -> CPU:
    cpu = CPU(Memory(size))
    if setup:
        setup(cpu)
    cpu.mem.write(0, word)
    cpu.step()
    return cpu


# ---------------------------------------------------------------- basics


def test_memory_read_write():
    m = Memory(16)
    m.write(3, 0x1_0000_0001)  # wider than 32 bits, gets masked
    assert m.read(3) == 1


def test_task_and_interrupt_register_contexts_are_independent():
    cpu = CPU(Memory(16))
    cpu.regs.a[3] = 0x1111_1111
    cpu.regs.b[4] = 0x2222_2222
    cpu.regs.s[5] = 0x3333_3333

    cpu.enter_interrupt_mode()
    assert cpu.regs.a[3] == 0
    assert cpu.regs.b[4] == 0
    assert cpu.regs.s[5] == 0
    cpu.regs.a[3] = 0xAAAA_AAAA

    cpu.enter_task_mode()
    assert cpu.regs.a[3] == 0x1111_1111
    assert cpu.regs.b[4] == 0x2222_2222
    assert cpu.regs.s[5] == 0x3333_3333

    cpu.enter_interrupt_mode()
    assert cpu.regs.a[3] == 0xAAAA_AAAA


def test_unknown_opcode_halts():
    cpu = CPU(Memory(16))
    cpu.mem.write(0, 0xFFFF_FFFF)
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert cpu.halted


# ---------------------------------------------------------------- Format I layout


def test_format_i_field_layout_matches_card():
    # f | a(25-23) | k(22-20) | b(19-17) | i(16) | s(15-13) | y(12-0)
    word = encode_format_i(0o10, a=5, k=6, b=3, i=1, s=2, y=0o1234)
    inst = decode(word)
    assert (inst.f, inst.a, inst.k, inst.b, inst.i, inst.s, inst.y) == \
        (0o10, 5, 6, 3, 1, 2, 0o1234)
    assert word == (0o10 << 26) | (5 << 23) | (6 << 20) | (3 << 17) | \
        (1 << 16) | (2 << 13) | 0o1234


def test_deposited_la_a0_5_word_is_k0_constant():
    # The word the user deposited by hand: 04000000005
    inst = decode(0o04000000005)
    assert (inst.f, inst.a, inst.k, inst.sy) == (0o10, 0, 0, 5)
    cpu = run_one(0o04000000005)
    assert cpu.regs.a[0] == 5
    assert cpu.regs.p == 1


def test_effective_address_is_y_plus_b_plus_s():
    cpu = CPU(Memory(256))
    cpu.regs.b[2] = 5
    cpu.regs.s[3] = 7
    inst = decode(encode_format_i(0o10, a=1, k=3, b=2, s=3, y=18))
    assert effective_address(cpu, inst) == 30


def test_effective_address_uses_only_lower_16_bits_of_b():
    cpu = CPU(Memory(256))
    cpu.regs.b[1] = 0x7_0004  # upper 3 bits are base-designation only
    inst = decode(encode_format_i(0o10, a=0, k=3, b=1, y=10))
    assert effective_address(cpu, inst) == 14


def test_b_field_zero_means_no_indexing():
    cpu = CPU(Memory(256))
    cpu.regs.b[0] = 99
    inst = decode(encode_format_i(0o10, a=0, k=3, b=0, y=10))
    assert effective_address(cpu, inst) == 10


def test_normal_indirect_address_word():
    # i=1: address 10 holds a normal indirect word (c=10) pointing at 30 + B1
    def setup(c):
        c.regs.b[1] = 2
        c.mem.write(10, (0b10 << 30) | (1 << 17) | 30)
        c.mem.write(32, 0o777)

    cpu = run_one(encode_format_i(0o10, a=0, k=3, i=1, y=10), setup)
    assert cpu.regs.a[0] == 0o777


def test_character_indirect_halts_until_implemented():
    cpu = CPU(Memory(64))
    cpu.mem.write(10, 0b01 << 30)
    cpu.mem.write(0, encode_format_i(0o10, a=0, k=3, i=1, y=10))
    with pytest.raises(IllegalInstruction, match="character"):
        cpu.step()
    assert cpu.halted


# ---------------------------------------------------------------- k: read


WORD = 0x89AB_CDEF


@pytest.mark.parametrize(
    ("k", "expected"),
    [
        (1, 0xFFFF_CDEF),  # Y 15-0 sign extended (bit 15 set)
        (2, 0xFFFF_89AB),  # Y 31-16 sign extended (bit 31 set)
        (3, 0x89AB_CDEF),  # whole word
        (4, 0x0000_00EF),  # Y 7-0 zero extended
        (5, 0x0000_00CD),  # Y 15-8 zero extended
        (6, 0x0000_00AB),  # Y 23-16 zero extended
        (7, 0x0000_0089),  # Y 31-24 zero extended
    ],
)
def test_la_k_designator_read(k, expected):
    cpu = run_one(
        encode_format_i(0o10, a=2, k=k, y=40),
        setup=lambda c: c.mem.write(40, WORD),
    )
    assert cpu.regs.a[2] == expected


def test_k1_and_k2_positive_halves_are_not_sign_extended():
    setup = lambda c: c.mem.write(40, 0x1234_5678)  # noqa: E731
    assert run_one(encode_format_i(0o10, a=0, k=1, y=40), setup).regs.a[0] == 0x5678
    assert run_one(encode_format_i(0o10, a=0, k=2, y=40), setup).regs.a[0] == 0x1234


def test_k0_constant_is_sign_extended():
    cpu = run_one(encode_format_i(0o10, a=1, k=0, y=0o177772))  # 16-bit -5
    assert cpu.regs.a[1] == to_word(-5)


def test_k0_constant_adds_bb():
    cpu = run_one(
        encode_format_i(0o10, a=1, k=0, b=4, y=10),
        setup=lambda c: c.regs.b.__setitem__(4, 7),
    )
    assert cpu.regs.a[1] == 17


def test_k0_does_not_read_memory():
    cpu = run_one(
        encode_format_i(0o10, a=0, k=0, y=5),
        setup=lambda c: c.mem.write(5, 0o777),
    )
    assert cpu.regs.a[0] == 5


def test_k_applies_to_arithmetic_instructions():
    def setup(c):
        c.regs.a[3] = 100
        c.mem.write(40, 0x0000_FFFE)  # lower half = 16-bit -1

    # k=1: lower half sign extended -> -1 ; 100 + (-1) = 99
    assert run_one(encode_format_i(0o14, a=3, k=1, y=40), setup).regs.a[3] == 99
    # k=3: whole word, positive 65534
    assert run_one(encode_format_i(0o14, a=3, k=3, y=40), setup).regs.a[3] == 100 + 0xFFFE


# ---------------------------------------------------------------- k: store


@pytest.mark.parametrize(
    ("k", "expected"),
    [
        (1, 0x1111_CDEF),  # A 15-0 -> Y 15-0, upper unchanged
        (2, 0xCDEF_1111),  # A 15-0 -> Y 31-16, lower unchanged
        (3, 0x89AB_CDEF),  # whole word
        (4, 0x1111_11EF),  # A 7-0 -> Y 7-0
        (5, 0x1111_EF11),  # A 7-0 -> Y 15-8
        (6, 0x11EF_1111),  # A 7-0 -> Y 23-16
        (7, 0xEF11_1111),  # A 7-0 -> Y 31-24
    ],
)
def test_sa_k_designator_store(k, expected):
    def setup(c):
        c.regs.a[1] = WORD
        c.mem.write(40, 0x1111_1111)

    cpu = run_one(encode_format_i(0o24, a=1, k=k, y=40), setup)
    assert cpu.mem.read(40) == expected


def test_store_with_k0_is_illegal():
    cpu = CPU(Memory(64))
    cpu.mem.write(0, encode_format_i(0o24, a=1, k=0, y=40))
    with pytest.raises(IllegalInstruction, match="k=0"):
        cpu.step()
    assert cpu.halted


# ---------------------------------------------------------------- k: replace


def test_replace_increment_on_upper_half():
    def setup(c):
        c.mem.write(40, 0x0007_ABCD)

    cpu = run_one(encode_format_i(0o35, a=2, k=2, y=40), setup)  # RI
    assert cpu.regs.a[2] == 8
    assert cpu.mem.read(40) == 0x0008_ABCD


def test_replace_add_writes_aa_plus_1_and_memory():
    def setup(c):
        c.regs.a[3] = 5
        c.mem.write(40, 10)

    cpu = run_one(encode_format_i(0o34, a=3, k=3, y=40), setup)  # RA
    assert cpu.regs.a[3] == 5
    assert cpu.regs.a[4] == 15
    assert cpu.mem.read(40) == 15


def test_replace_with_k0_is_illegal_and_changes_nothing():
    cpu = CPU(Memory(64))
    cpu.regs.a[2] = 77
    cpu.mem.write(0, encode_format_i(0o35, a=2, k=0, y=1))
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert cpu.regs.a[2] == 77


# ---------------------------------------------------------------- Format I ops


def test_load_a_preserves_negative_zero():
    cpu = run_one(encode_format_i(0o10, a=0, y=4), lambda c: c.mem.write(4, MASK))
    assert cpu.regs.a[0] == MASK


def test_lxb_increments_lower_16_bits_of_bb():
    def setup(c):
        c.regs.b[4] = 10
        c.mem.write(6, 0xFFFF_FFFF)

    cpu = run_one(encode_format_i(0o11, a=2, b=4, y=6), setup)  # Y = 6 + 10 = 16
    assert cpu.regs.a[2] == 0
    assert cpu.regs.b[4] == 11


def test_lxb_increment_wraps_within_16_bits_and_keeps_upper_bits():
    cpu = run_one(
        encode_format_i(0o11, a=3, b=6, y=5),
        setup=lambda c: c.regs.b.__setitem__(6, 0x7_FFFF),
        size=1 << 18,  # Bb also indexes the load: Y = 5 + 0xFFFF
    )
    assert cpu.regs.b[6] == 0x7_0000


def test_ldif_and_wrap_to_a0():
    def setup(c):
        c.regs.a[7] = to_word(10)
        c.mem.write(7, to_word(4))

    cpu = run_one(encode_format_i(0o12, a=7, y=7), setup)
    assert cpu.regs.a[7] == to_word(10)
    assert cpu.regs.a[0] == to_word(-6)


def test_ana_ones_complement():
    def setup(c):
        c.regs.a[7] = to_word(-5)
        c.mem.write(8, to_word(10))

    assert run_one(encode_format_i(0o13, a=7, y=8), setup).regs.a[7] == to_word(-15)


def test_lna_lm_sna_sm():
    assert run_one(encode_format_i(0o16, a=1, k=0, y=5)).regs.a[1] == to_word(-5)
    assert run_one(encode_format_i(0o17, a=1, k=0, y=0o177772)).regs.a[1] == 5

    def setup(c):
        c.regs.a[2] = to_word(-9)

    assert run_one(encode_format_i(0o26, a=2, y=40), setup).mem.read(40) == 9
    assert run_one(encode_format_i(0o27, a=2, y=40), setup).mem.read(40) == 9


def test_lb_ab_anb_sb():
    cpu = run_one(encode_format_i(0o20, a=3, k=0, y=100))
    assert cpu.regs.b[3] == 100
    cpu = run_one(encode_format_i(0o21, a=3, k=0, y=5),
                  lambda c: c.regs.b.__setitem__(3, 10))
    assert cpu.regs.b[3] == 15
    cpu = run_one(encode_format_i(0o22, a=3, k=0, y=5),
                  lambda c: c.regs.b.__setitem__(3, 10))
    assert cpu.regs.b[3] == 5
    cpu = run_one(encode_format_i(0o23, a=3, k=1, y=40),
                  lambda c: c.regs.b.__setitem__(3, 0o1234))
    assert cpu.mem.read(40) == 0o1234


def test_multiply_and_divide():
    cpu = run_one(encode_format_i(0o40, a=2, k=0, y=7),
                  lambda c: c.regs.a.__setitem__(2, to_word(-6)))
    product = (cpu.regs.a[3] << 32) | cpu.regs.a[2]  # A3 is the high word
    assert product == (~42) & ((1 << 64) - 1)

    def setup(c):
        c.regs.a[3] = 0   # high word of the dividend
        c.regs.a[2] = 47  # low word

    cpu = run_one(encode_format_i(0o41, a=2, k=0, y=5), setup)
    assert cpu.regs.a[2] == 9
    assert cpu.regs.a[3] == 2


def test_compare_with_k0_constant():
    cpu = run_one(encode_format_i(0o44, a=0, k=0, y=3),
                  lambda c: c.regs.a.__setitem__(0, 3))
    assert cpu.equal is True
    cpu = run_one(encode_format_i(0o44, a=0, k=0, y=3),
                  lambda c: c.regs.a.__setitem__(0, to_word(-1)))
    assert cpu.compare_result == -1


def test_cxi():
    cpu = run_one(encode_format_i(0o43, a=1, k=0, y=10),
                  lambda c: c.regs.b.__setitem__(1, 4))
    assert cpu.within_limits is True and cpu.regs.b[1] == 5
    cpu = run_one(encode_format_i(0o43, a=1, k=0, y=10),
                  lambda c: c.regs.b.__setitem__(1, 10))
    assert cpu.within_limits is False and cpu.regs.b[1] == 0


def test_format_i_sequence():
    cpu = CPU(Memory(64))
    cpu.mem.load([
        encode_format_i(0o10, a=1, y=20),
        encode_format_i(0o11, a=2, b=5, y=21),
        encode_format_i(0o12, a=1, y=22),
        encode_format_i(0o13, a=2, y=23),
    ])
    cpu.mem.load([12, 30, 5, 10], 20)

    assert cpu.run(max_steps=4) == 4
    assert cpu.regs.a[1] == 12
    assert cpu.regs.b[5] == 1
    assert cpu.regs.a[2] == sub(to_word(-7), to_word(10))


def test_lbmp_loads_bits_17_0_into_sa_only():
    def setup(c):
        c.mem.write(40, 0o37700000123)  # bits 31-18 set, bits 17-0 = 123
        c.mem.write(41, 0o12345)        # Y+1 (SPR word) must be ignored for now

    cpu = run_one(encode_format_ii(f=0o05, a=2, f2=4, y=40), setup)
    assert cpu.regs.s[2] == 0o123
    assert cpu.regs.s[1] == 0 and cpu.regs.s[3] == 0
    assert disassemble(encode_format_ii(f=0o05, a=2, f2=4, y=40)) == "LBMP S2, 50"


def test_lb_and_lbmp_set_up_offsets_for_la():
    cpu = CPU(Memory(256))
    cpu.mem.load([
        encode_format_i(0o20, a=1, k=0, y=0o10),         # LB   B1, =10
        encode_format_ii(f=0o05, a=1, f2=4, y=0o300),    # LBMP S1, 300
        encode_format_i(0o10, a=0, k=3, b=1, s=1, y=0o20),  # LA A0, 20,B1,S1 k3
    ])
    cpu.mem.write(0o300, 0o100)
    cpu.mem.write(0o130, 0o777)  # 20 + 10 + 100
    cpu.run(3)
    assert cpu.regs.b[1] == 0o10
    assert cpu.regs.s[1] == 0o100
    assert cpu.regs.a[0] == 0o777


# ---------------------------------------------------------------- disassembly


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        (encode_format_i(0o10, a=3, y=20), "LA A3, 24 k3"),
        (encode_format_i(0o10, a=0, k=0, y=5), "LA A0, =5"),
        (encode_format_i(0o10, a=0, k=0, b=2, y=5), "LA A0, =5+B2"),
        (encode_format_i(0o11, a=4, b=5, y=21), "LXB A4, 25,B5 k3"),
        (encode_format_i(0o24, a=1, k=5, s=2, y=21), "SA A1, 25,S2 k5"),
        (encode_format_i(0o20, a=3, k=1, y=7), "LB B3, 7 k1"),
    ],
)
def test_format_i_disassembly(word, expected):
    assert disassemble(word) == expected


def test_format_ii_names_disassemble():
    for entry in CATALOG:
        if entry.fmt != "II":
            continue
        a = int(entry.sel.split("=")[1]) if entry.sel else 2
        word = encode_format_ii(f=entry.f, a=a, f2=entry.sub, b=3, y=4)
        assert disassemble(word).startswith(entry.mnemonic), entry.mnemonic


def test_format_ii_alp_is_distinct_from_format_i_aa():
    alp = encode_format_ii(f=0o01, a=3, f2=4, y=0x25)
    aa = encode_format_i(0o14, a=3, y=0x25)

    assert decode(alp).f == 0o01 and decode(alp).f2 == 4
    assert disassemble(alp) == "ALP A3, 45"
    assert disassemble(aa) == "AA A3, 45 k3"

    cpu = CPU(Memory(128))
    cpu.regs.a[3] = 0x0000_003F
    cpu.mem.write(0x25, 0x0000_005A)
    cpu.mem.write(0, alp)
    cpu.step()
    # ALP: (Aa+1) + (Y) AND (Aa) -> Aa+1
    assert cpu.regs.a[3] == 0x0000_003F
    assert cpu.regs.a[4] == add(0, 0x0000_001A)


# ---------------------------------------------------------------- misc


def test_asr_compare_state_supports_jumps():
    cpu = CPU(Memory(16))
    cpu.set_signed_compare(-1, 0)
    assert cpu.compare_result == -1
    assert cpu.equal is False

    cpu.set_signed_compare(0, 0)
    assert cpu.compare_result == 0
    assert cpu.equal is True

    cpu.set_signed_compare(1, 0)
    assert cpu.compare_result == 1


def test_catalog_has_no_duplicate_codes_or_mnemonics():
    keys = [(e.fmt, e.f, e.sub, e.sel) for e in CATALOG]
    assert len(keys) == len(set(keys))
    names = [e.mnemonic for e in CATALOG]
    assert len(names) == len(set(names))
