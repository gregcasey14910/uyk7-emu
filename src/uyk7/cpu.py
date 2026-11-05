"""CPU state and the fetch/decode/execute loop."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import isa
from .memory import Memory
from .word import MASK


class IllegalInstruction(Exception):
    pass


@dataclass
class Registers:
    # TODO: replace with the real register file from the architecture reference.
    a: list[int] = field(default_factory=lambda: [0] * 8)  # arithmetic registers
    b: list[int] = field(default_factory=lambda: [0] * 8)  # index registers
    p: int = 0  # program counter


class CPU:
    def __init__(self, memory: Memory | None = None):
        self.mem = memory or Memory()
        self.regs = Registers()
        self.halted = False
        self.cycles = 0

    def reset(self, start: int = 0) -> None:
        self.regs = Registers(p=start)
        self.halted = False
        self.cycles = 0

    def fetch(self) -> int:
        word = self.mem.read(self.regs.p)
        self.regs.p = (self.regs.p + 1) & MASK
        return word

    def step(self) -> None:
        if self.halted:
            return
        pc = self.regs.p
        inst = isa.decode(self.fetch())
        handler = isa.DISPATCH.get(inst.f)
        if handler is None:
            self.halted = True
            raise IllegalInstruction(f"opcode {inst.f:o} at P={pc:o} (octal)")
        handler(self, inst)
        self.cycles += 1

    def run(self, max_steps: int | None = None) -> int:
        steps = 0
        while not self.halted and (max_steps is None or steps < max_steps):
            self.step()
            steps += 1
        return steps
