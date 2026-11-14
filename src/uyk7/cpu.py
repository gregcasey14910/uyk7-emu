"""CPU state and the fetch/decode/execute loop."""

from __future__ import annotations

from dataclasses import dataclass, field

from . import isa
from .isa import IllegalInstruction
from .memory import Memory, MemoryError_
from .word import MASK

__all__ = ["CPU", "IllegalInstruction", "Registers"]


@dataclass
class Registers:
    a: list[int] = field(default_factory=lambda: [0] * 8)  # accumulators A0-A7
    b: list[int] = field(default_factory=lambda: [0] * 8)  # index registers B0-B7 (B0 unused)
    s: list[int] = field(default_factory=lambda: [0] * 8)  # base registers S0-S7
    p: int = 0  # program counter


class CPU:
    def __init__(self, memory: Memory | None = None):
        self.mem = memory or Memory()
        self.task_regs = Registers()
        self.interrupt_regs = Registers()
        self.mode = "task"
        self.regs = self.task_regs
        self.halted = False
        self.cycles = 0
        self.condition = 0
        self.equal = True
        self.overflow = False
        self.task_asr = 0
        self.interrupt_asr = 0
        self.compare_result = 0
        self.within_limits = True

    @property
    def asr(self) -> int:
        if self.mode == "interrupt":
            return self.interrupt_asr
        return self.task_asr

    @asr.setter
    def asr(self, value: int) -> None:
        if self.mode == "interrupt":
            self.interrupt_asr = value & MASK
        else:
            self.task_asr = value & MASK

    def enter_task_mode(self) -> None:
        self.mode = "task"
        self.regs = self.task_regs

    def enter_interrupt_mode(self) -> None:
        self.mode = "interrupt"
        self.regs = self.interrupt_regs

    def switch_mode(self, mode: str) -> None:
        if mode == "task":
            self.enter_task_mode()
        elif mode == "interrupt":
            self.enter_interrupt_mode()
        else:
            raise ValueError("mode must be 'task' or 'interrupt'")

    def set_compare(self, left: int, right: int) -> None:
        left &= MASK
        right &= MASK
        self.compare_result = -1 if left < right else (1 if left > right else 0)
        self.equal = left == right
        self.condition = 0
        if self.equal:
            self.condition |= 0b001
        elif left > right:
            self.condition |= 0b010
        else:
            self.condition |= 0b100

    def set_signed_compare(self, left: int, right: int) -> None:
        def signed(word: int) -> int:
            word &= MASK
            return word - (1 << 32) if word & (1 << 31) else word

        a = signed(left)
        b = signed(right)
        self.compare_result = -1 if a < b else (1 if a > b else 0)
        self.equal = a == b
        if self.equal:
            self.condition = 0b001
        elif a > b:
            self.condition = 0b010
        else:
            self.condition = 0b100

    def set_limits(self, lower_value: int, upper_value: int, value: int) -> None:
        self.within_limits = lower_value <= value <= upper_value

    def reset(self, start: int = 0) -> None:
        self.task_regs = Registers(p=start)
        self.interrupt_regs = Registers(p=start)
        self.mode = "task"
        self.regs = self.task_regs
        self.halted = False
        self.cycles = 0
        self.condition = 0
        self.equal = True
        self.overflow = False
        self.asr = 0
        self.compare_result = 0
        self.within_limits = True

    def fetch(self) -> int:
        word = self.mem.read(self.regs.p)
        self.regs.p = (self.regs.p + 1) & MASK
        return word

    def step(self) -> None:
        if self.halted:
            return
        pc = self.regs.p
        inst = isa.decode(self.fetch())
        handler = isa.FORMAT_II_DISPATCH.get((inst.f, inst.f2))
        if handler is None:
            handler = isa.DISPATCH.get(inst.f)
        if handler is None:
            self.halted = True
            raise IllegalInstruction(f"opcode {inst.f:o} at P={pc:o} (octal)")
        try:
            handler(self, inst)
        except (IllegalInstruction, MemoryError_) as error:
            self.halted = True
            raise IllegalInstruction(f"{error} at P={pc:o} (octal)") from error
        self.cycles += 1

    def run(self, max_steps: int | None = None) -> int:
        steps = 0
        while not self.halted and (max_steps is None or steps < max_steps):
            self.step()
            steps += 1
        return steps
