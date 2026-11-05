import pytest

from uyk7 import CPU, Memory
from uyk7.cpu import IllegalInstruction
from uyk7.isa import (
    REPERTOIRE_PAGE1,
    decode,
    disassemble,
    encode_format_i,
    encode_format_ii,
    Instruction,
)
from uyk7.word import MASK, add, sub, to_word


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


def test_load_a_opcode_10():
    cpu = CPU(Memory(16))
    cpu.mem.write(5, 0x1234_5678)
    cpu.mem.write(0, encode_format_i(0o10, a=3, y=5))

    cpu.step()

    assert cpu.regs.a[3] == 0x1234_5678
    assert cpu.regs.p == 1


def test_load_a_opcode_10_preserves_negative_zero():
    cpu = CPU(Memory(16))
    cpu.mem.write(4, MASK)
    cpu.mem.write(0, encode_format_i(0o10, a=0, y=4))

    cpu.step()

    assert cpu.regs.a[0] == MASK


def test_load_a_and_index_b_opcode_11():
    cpu = CPU(Memory(16))
    cpu.regs.b[4] = 10
    cpu.mem.write(6, 0xFFFF_FFFF)
    cpu.mem.write(0, encode_format_i(0o11, a=2, b=4, y=6))

    cpu.step()

    assert cpu.regs.a[2] == 0xFFFF_FFFF
    assert cpu.regs.b[4] == 11


def test_load_a_and_index_b_opcode_11_wraps_b_register():
    cpu = CPU(Memory(16))
    cpu.regs.b[6] = MASK
    cpu.mem.write(5, 99)
    cpu.mem.write(0, encode_format_i(0o11, a=3, b=6, y=5))

    cpu.step()

    assert cpu.regs.a[3] == 99
    assert cpu.regs.b[6] == 0


def test_load_difference_opcode_12():
    cpu = CPU(Memory(16))
    cpu.regs.a[5] = 3
    cpu.mem.write(7, 10)
    cpu.mem.write(0, encode_format_i(0o12, a=5, y=7))

    cpu.step()

    assert cpu.regs.a[5] == 3
    assert cpu.regs.a[6] == 7


def test_load_difference_opcode_12_wraps_destination_to_a0():
    cpu = CPU(Memory(16))
    cpu.regs.a[15] = to_word(10)
    cpu.mem.write(7, to_word(4))
    cpu.mem.write(0, encode_format_i(0o12, a=15, y=7))

    cpu.step()

    assert cpu.regs.a[15] == to_word(10)
    assert cpu.regs.a[0] == to_word(-6)


def test_format_i_disassembly():
    assert disassemble(encode_format_i(0o10, a=3, y=20)) == "LA A3, 24"
    assert disassemble(encode_format_i(0o11, a=4, b=5, y=21)) == "LXB A4, B5, 25"
    assert disassemble(encode_format_i(0o12, a=3, y=22)) == "LDIF A3, 26"
    assert disassemble(encode_format_i(0o13, a=3, y=23)) == "ANA A3, 27"


@pytest.mark.parametrize(
    ("word", "expected"),
    [
        (encode_format_i(0o10, a=3, y=20), "LA A3, 24"),
        (encode_format_i(0o11, a=4, b=5, y=21), "LXB A4, B5, 25"),
        (encode_format_i(0o12, a=3, y=22), "LDIF A3, 26"),
        (encode_format_i(0o13, a=3, y=23), "ANA A3, 27"),
    ],
)
def test_format_i_disassembly_for_each_opcode(word, expected):
    assert disassemble(word) == expected


def test_subtract_a_opcode_13():
    cpu = CPU(Memory(16))
    cpu.regs.a[7] = 10
    cpu.mem.write(8, 3)
    cpu.mem.write(0, encode_format_i(0o13, a=7, y=8))

    cpu.step()

    assert cpu.regs.a[7] == 7


def test_subtract_a_opcode_13_uses_ones_complement_arithmetic():
    cpu = CPU(Memory(16))
    cpu.regs.a[7] = to_word(-5)
    cpu.mem.write(8, to_word(10))
    cpu.mem.write(0, encode_format_i(0o13, a=7, y=8))

    cpu.step()

    assert cpu.regs.a[7] == to_word(-15)


def test_format_i_decode_fields_for_opcode_10_through_13():
    for opcode in range(0o10, 0o14):
        inst = decode(encode_format_i(opcode, a=15, b=12, y=0x12345))

        assert inst.f == opcode
        assert inst.a == 15
        assert inst.b == 12
        assert inst.y == 0x12345


def test_opcode_10_through_13_execute_in_sequence():
    cpu = CPU(Memory(32))
    cpu.mem.write(0, encode_format_i(0o10, a=1, y=20))
    cpu.mem.write(1, encode_format_i(0o11, a=2, b=5, y=21))
    cpu.mem.write(2, encode_format_i(0o12, a=1, y=22))
    cpu.mem.write(3, encode_format_i(0o13, a=2, y=23))
    cpu.mem.write(20, 12)
    cpu.mem.write(21, 30)
    cpu.mem.write(22, 5)
    cpu.mem.write(23, 10)

    assert cpu.run(max_steps=4) == 4

    assert cpu.regs.a[1] == 12
    assert cpu.regs.b[5] == 1
    assert cpu.regs.a[2] == sub(to_word(-7), to_word(10))


def test_page_1_repertoire_names_disassemble():
    for opcode, mnemonic in REPERTOIRE_PAGE1.items():
        word = encode_format_i(opcode, a=2, b=3, y=4)

        assert disassemble(word).startswith(mnemonic + " ")


def test_first_22_page_1_instructions_dispatch():
    first_22_opcodes = [
        0o10, 0o11, 0o12, 0o13, 0o14, 0o15, 0o16, 0o17,
        0o20, 0o22, 0o23, 0o24, 0o25, 0o26, 0o27,
        0o30, 0o31, 0o32, 0o33, 0o34, 0o35, 0o36,
    ]

    for opcode in first_22_opcodes:
        cpu = CPU(Memory(128))
        cpu.regs.a[3] = 0x0F0F_0F0F
        cpu.regs.a[4] = 0x00FF_FF00
        cpu.regs.b[5] = 7
        cpu.mem.write(40, 0x1234_5678)
        cpu.mem.write(41, 0x0000_00FF)
        cpu.mem.write(0, encode_format_i(opcode, a=3, b=5, y=40))

        cpu.step()

        assert cpu.cycles == 1


def test_format_ii_alp_is_distinct_from_format_i_aa():
    alp = encode_format_ii(f=0o01, a=3, f2=4, y=0x25)
    aa = encode_format_i(0o14, a=3, y=0x25)

    assert decode(alp).f == 0o01
    assert decode(alp).f2 == 4
    assert disassemble(alp) == "ALP A3, 45"

    assert decode(aa).f == 0o14
    assert disassemble(aa) == "AA A3, 45"

    cpu = CPU(Memory(128))
    cpu.regs.a[3] = 0x0000_003F
    cpu.mem.write(0x25, 0x0000_005A)
    cpu.mem.write(0, alp)
    cpu.step()
    assert cpu.regs.a[3] == add(0x0000_003F, 0x0000_001A)


def test_format_i_effective_address_uses_y_b_and_s():
    cpu = CPU(Memory(256))
    cpu.regs.b[2] = 5
    cpu.regs.s[3] = 7
    cpu.mem.write(30, 99)
    cpu.mem.write(0, encode_format_i(0o10, a=1, b=2, y=18))

    inst = decode(cpu.mem.read(0))
    inst = Instruction(
        raw=inst.raw, f=inst.f, a=inst.a, b=inst.b, y=18, f2=0,
        i=1, s=3, a2=0, b2=0, y2=18,
    )
    from uyk7.isa import _operand_address

    assert _operand_address(cpu, inst) == 30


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


def test_repertoire_identity_catalog_has_no_duplicate_format_keys():
    from uyk7.isa import REPERTOIRE_IDENTITIES

    keys = list(REPERTOIRE_IDENTITIES)
    assert len(keys) == len(set(keys))
