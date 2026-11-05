import pytest

from uyk7 import CPU, Memory
from uyk7.cpu import IllegalInstruction


def test_memory_read_write():
    m = Memory(16)
    m.write(3, 0x1_0000_0001)  # wider than 32 bits, gets masked
    assert m.read(3) == 1


def test_unknown_opcode_halts():
    cpu = CPU(Memory(16))
    cpu.mem.write(0, 0xFFFF_FFFF)
    with pytest.raises(IllegalInstruction):
        cpu.step()
    assert cpu.halted
