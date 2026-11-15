"""CPU state and the fetch/decode/execute loop.

Sources: AN/UYK-7 Repertoire of Instructions card (May 1971), pages 5-6
(Active Status Register, control memory assignment, instruction formats).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import isa, ops  # noqa: F401  (ops registers the instruction handlers)
from .isa import ADDRESS_MASK, IllegalInstruction
from .memory import Memory, MemoryError_
from .word import MASK, to_int

__all__ = ["CPU", "IllegalInstruction", "Registers"]

# Active Status Register (ASR) bits, card page 5.
ASR_CD_OUTSIDE = 1 << 0      # compare designator: 0 within limits, 1 outside limits
ASR_CD_GE = 1 << 1           # compare designator: 0 less than, 1 greater than or equal
ASR_CD_EQUAL = 1 << 2        # compare designator: 0 not equal, 1 equal
ASR_OVERFLOW = 1 << 3        # fixed point overflow designator (OD)
ASR_LOAD_BASE_ENABLE = 1 << 8
ASR_MODE_BITS = 0b111 << 9   # bits 9-11: 1 = interrupt mode, 0 = task mode
ASR_CLASS_III_LOCKOUT = 1 << 12
ASR_CLASS_II_LOCKOUT = 1 << 13
ASR_CLASS_I_LOCKOUT = 1 << 14
ASR_LOWER = 1 << 15          # upper/lower: 1 = next instruction is the lower halfword
ASR_MASK = (1 << 23) - 1

# Interrupt class -> base CMR address of ICW, DSW(ASR), DSW(status), DSW(P).
INTERRUPT_BASE = {1: 0o140, 2: 0o144, 3: 0o150, 4: 0o154}

# Stop reasons that a restart continues from (as opposed to errors).
RESTARTABLE = {"HALT", "WAIT", "STOP SWITCH"}


@dataclass
class Registers:
    a: list[int] = field(default_factory=lambda: [0] * 8)  # accumulators A0-A7
    b: list[int] = field(default_factory=lambda: [0] * 8)  # index registers B0-B7 (B0 unused)
    s: list[int] = field(default_factory=lambda: [0] * 8)  # base registers S0-S7
    p: int = 0  # program counter (kept equal in both banks)


@dataclass
class IOC:
    monitor_enable: int = 0
    monitor_clock: int = 0
    initiated: list[int] = field(default_factory=list)


class CPU:
    def __init__(self, memory: Memory | None = None):
        self.mem = memory or Memory()
        # Console switches 1-7: 1-3 jump switches, 4-7 stop switches.
        self.switches: set[int] = set()
        # Privileged-instruction checking is off by default so test programs
        # can run in task mode; turn it on to model the real machine.
        self.enforce_privilege = False
        self.reset()

    # ------------------------------------------------------------ state

    def reset(self, start: int = 0) -> None:
        self.task_regs = Registers(p=start)
        self.interrupt_regs = Registers(p=start)
        self.regs = self.task_regs
        self.asr = 0
        self.halted = False
        # U register: the instruction register. Figure 1-14 (CP block diagram) shows
        # it loaded from the I (instruction) bus, upper half feeding the function
        # translator and lower half the address adder. Here: the word holding the
        # instruction most recently fetched for execution.
        self.u = 0
        # Other Figure 1-14 registers shown by REGISTER SELECT:
        #   Y  final operand address, computed to go to memory for the operand
        #   M  the operand address currently being sent to memory (any operand
        #      read or write, indirect words included)
        #   D, Q  results of operand creation: D = the operand (k-designator field,
        #      constant, or the word at Y); Q = second word of a two-word operand
        #   R  repeat counter for RP (Repeat)
        self.y = self.m = self.d = self.q = self.r = 0
        self.stop_reason = ""
        self.stop_indicator: int | None = None  # console stop light: 4 = HALT, 5-7 = stop switch
        self.cycles = 0
        self.breakpoint = 0
        self.monitor_clock = 0
        self.spr = [0] * 8
        self.sir = [0] * 8
        self.cmr_other: dict[int, int] = {}
        self.ioc = [IOC() for _ in range(4)]
        self.ipi_sent = 0
        self.real_time_clock = 0
        self.interrupt_stack: list[int] = []
        self.last_store: int | None = None

    @property
    def mode(self) -> str:
        return "interrupt" if self.asr & ASR_MODE_BITS else "task"

    def _sync_bank(self) -> None:
        target = self.interrupt_regs if self.asr & ASR_MODE_BITS else self.task_regs
        if target is not self.regs:
            target.p = self.regs.p
            self.regs = target

    def enter_task_mode(self) -> None:
        self.asr &= ~ASR_MODE_BITS
        self._sync_bank()

    def enter_interrupt_mode(self) -> None:
        self.asr |= ASR_MODE_BITS
        self._sync_bank()

    def switch_mode(self, mode: str) -> None:
        if mode == "task":
            self.enter_task_mode()
        elif mode == "interrupt":
            self.enter_interrupt_mode()
        else:
            raise ValueError("mode must be 'task' or 'interrupt'")

    def set_asr(self, value: int) -> None:
        self.asr = value & ASR_MASK
        self._sync_bank()

    def _flag(self, bit: int) -> bool:
        return bool(self.asr & bit)

    def _set_flag(self, bit: int, on: bool) -> None:
        self.asr = (self.asr | bit) if on else (self.asr & ~bit)

    @property
    def lower(self) -> bool:
        return self._flag(ASR_LOWER)

    @property
    def equal(self) -> bool:
        return self._flag(ASR_CD_EQUAL)

    @property
    def greater_or_equal(self) -> bool:
        return self._flag(ASR_CD_GE)

    @property
    def within_limits(self) -> bool:
        return not self._flag(ASR_CD_OUTSIDE)

    @within_limits.setter
    def within_limits(self, value: bool) -> None:
        self._set_flag(ASR_CD_OUTSIDE, not value)

    @property
    def overflow(self) -> bool:
        return self._flag(ASR_OVERFLOW)

    @overflow.setter
    def overflow(self, value: bool) -> None:
        self._set_flag(ASR_OVERFLOW, value)

    @property
    def compare_result(self) -> int:
        if self.equal:
            return 0
        return 1 if self.greater_or_equal else -1

    # ------------------------------------------------------------ compare designator

    def compare(self, left: int, right: int) -> None:
        """Set CD equal / greater-or-equal from two signed Python ints."""
        self._set_flag(ASR_CD_EQUAL, left == right)
        self._set_flag(ASR_CD_GE, left >= right)

    def set_compare(self, left: int, right: int) -> None:
        """Compare two ones' complement words (+0 equals -0)."""
        self.compare(to_int(left), to_int(right))

    def set_signed_compare(self, left: int, right: int) -> None:
        self.compare(left, right)

    def set_limits(self, lower_value: int, upper_value: int, value: int) -> None:
        """CD within if upper > value >= lower (card: (Aa+1) > Y >= (Aa))."""
        self.within_limits = lower_value <= value < upper_value

    def set_equal_only(self, equal: bool) -> None:
        self._set_flag(ASR_CD_EQUAL, equal)

    # ------------------------------------------------------------ control memory

    def cmr_read(self, addr: int) -> int:
        addr &= 0o177
        bank = self.interrupt_regs if addr & 0o100 else self.task_regs
        low = addr & 0o77
        if low < 0o10:
            return bank.a[low]
        if 0o11 <= low <= 0o17:
            return bank.b[low - 0o10]
        if 0o20 <= low <= 0o27:
            return bank.s[low - 0o20]
        if addr == 0o110:
            return self.monitor_clock
        if 0o60 <= addr <= 0o67:
            return self.breakpoint
        if 0o70 <= addr <= 0o77:
            return self.asr
        if 0o160 <= addr <= 0o167:
            return self.spr[addr - 0o160]
        if 0o170 <= addr <= 0o177:
            return self.sir[addr - 0o170]
        return self.cmr_other.get(addr, 0)

    def cmr_write(self, addr: int, value: int) -> None:
        addr &= 0o177
        bank = self.interrupt_regs if addr & 0o100 else self.task_regs
        low = addr & 0o77
        value &= MASK
        if low < 0o10:
            bank.a[low] = value
        elif 0o11 <= low <= 0o17:
            bank.b[low - 0o10] = value & ((1 << 19) - 1)
        elif 0o20 <= low <= 0o27:
            bank.s[low - 0o20] = value & ADDRESS_MASK
        elif addr == 0o110:
            self.monitor_clock = value & ((1 << 19) - 1)
        elif 0o60 <= addr <= 0o67:
            self.breakpoint = value & ((1 << 20) - 1)
        elif 0o70 <= addr <= 0o77:
            self.set_asr(value)
        elif 0o160 <= addr <= 0o167:
            self.spr[addr - 0o160] = value & ((1 << 21) - 1)
        elif 0o170 <= addr <= 0o177:
            self.sir[addr - 0o170] = value & ((1 << 21) - 1)
        else:
            self.cmr_other[addr] = value & ((1 << 20) - 1)

    # ------------------------------------------------------------ interrupts

    def enter_interrupt(self, interrupt_class: int, status: int) -> None:
        """Save ASR, status and P in the class's DSW, then go to its ICW."""
        base = INTERRUPT_BASE[interrupt_class]
        self.cmr_write(base + 1, self.asr)
        self.cmr_write(base + 2, status)
        self.cmr_write(base + 3, self.regs.p)
        self.interrupt_stack.append(interrupt_class)
        self.enter_interrupt_mode()
        self.jump(self.cmr_read(base))

    def interrupt_return(self) -> None:
        if not self.interrupt_stack:
            raise IllegalInstruction("IR with no interrupt to return from")
        base = INTERRUPT_BASE[self.interrupt_stack.pop()]
        saved_p = self.cmr_read(base + 3)
        self.set_asr(self.cmr_read(base + 1))
        self.regs.p = saved_p & ADDRESS_MASK

    # ------------------------------------------------------------ sequencing

    def jump(self, address: int, lower: bool = False) -> None:
        self.regs.p = address & ADDRESS_MASK
        self._set_flag(ASR_LOWER, lower)

    def stop(self, reason: str, indicator: int | None = None) -> None:
        self.halted = True
        self.stop_reason = reason
        self.stop_indicator = indicator

    def restart(self) -> None:
        """Continue after HALT, wait-for-interrupt or a stop switch."""
        if self.halted and self.stop_reason in RESTARTABLE:
            self.halted = False
            self.stop_reason = ""
            self.stop_indicator = None

    def check_privileged(self, mnemonic: str) -> None:
        if self.enforce_privilege and self.mode != "interrupt":
            raise IllegalInstruction(f"privileged instruction {mnemonic} in task mode")

    def fetch(self) -> int:
        word = self.mem.read(self.regs.p)
        self.regs.p = (self.regs.p + 1) & ADDRESS_MASK
        return word

    def step(self) -> None:
        if self.halted:
            return
        pc = self.regs.p
        lower = self.lower
        try:
            word = self.mem.read(pc)
            self.u = word & MASK
            fetched = self.mem.accesses
            if lower:
                self.jump(pc + 1, False)
                isa.execute_half(self, word & 0xFFFF)
            elif isa.is_half_opcode(word >> 26):
                self.jump(pc, True)
                isa.execute_half(self, word >> 16)
            else:
                self.jump(pc + 1, False)
                isa.execute_word(self, word)
            if self.mem.accesses != fetched:          # the instruction used memory
                self.m = self.mem.last_address
        except (IllegalInstruction, MemoryError_) as error:
            self.stop(str(error))
            where = f"{pc:o}{'L' if lower else ''}"
            raise IllegalInstruction(f"{error} at P={where} (octal)") from error
        self.cycles += 1
        self.real_time_clock = (self.real_time_clock + 1) & MASK

    def run(self, max_steps: int | None = None) -> int:
        steps = 0
        while not self.halted and (max_steps is None or steps < max_steps):
            self.step()
            steps += 1
        return steps


_DSW_PARTS = ("ICW", "DSW ASR storage", "DSW interrupt status code", "DSW P storage")


def cmr_name(address: int) -> str:
    """Name of a control memory (CMR) address 000-177, card page 5."""
    address &= 0o177
    interrupt = bool(address & 0o100)
    mode = "interrupt" if interrupt else "task"
    low = address & 0o77
    if low < 0o10:
        return f"A{low} accumulator ({mode})"
    if 0o11 <= low <= 0o17:
        return f"B{low - 0o10} index ({mode})"
    if 0o20 <= low <= 0o27:
        return f"S{low - 0o20} base ({mode})"
    if not interrupt:
        if low == 0o10:
            return "unassigned"
        if 0o60 <= low <= 0o67:
            return "breakpoint register"
        if 0o70 <= low <= 0o77:
            return "active status register (ASR)"
        return "unassigned (not usable)"
    if address == 0o110:
        return "CP monitor clock"
    if 0o140 <= address <= 0o157:
        class_ = (address - 0o140) // 4 + 1
        return f"class {'I' * class_ if class_ < 4 else 'IV'} {_DSW_PARTS[(address - 0o140) % 4]}"
    if 0o160 <= address <= 0o167:
        return f"SPR{address - 0o160} storage protection"
    if 0o170 <= address <= 0o177:
        return f"SIR{address - 0o170} segment identification"
    return "unassigned (not usable)"
