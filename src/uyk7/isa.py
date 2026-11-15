"""Instruction formats, operand addressing, dispatch and disassembly.

Formats (Repertoire card, page 6):

Format I    31-26 f | 25-23 a | 22-20 k  | 19-17 b | 16 i | 15-13 s | 12-0 y
Format II   31-26 f | 25-23 a | 22-20 f2 | 19-17 b | 16 i | 15-13 s | 12-0 y
Format III  31-26 f | 25-23 a | 22-21 f3 | 20 z | 19-17 b | 16 i | 15-13 s | 12-0 y
Format IV A (halfword) 15-10 f | 9-7 a | 6-4 f4 | 3-1 b | 0 i
Format IV B (halfword) 15-10 f | 9-7 a | 6-0 m

Operand address Y = y + (Bb) + (Ss). Only the lower 16 bits of a B register
take part in indexing; b=0 means no indexing. With i=1 the address points to
an indirect address word (normal c=10, or special c=00).

Instruction handlers live in ops.py and register themselves here.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from .repertoire import BY_MNEMONIC, CATALOG, Entry
from .word import MASK, SIGN, add, lower, negate, subtract_bits

if TYPE_CHECKING:
    from .cpu import CPU


class IllegalInstruction(Exception):
    pass


class FloatingPointError_(IllegalInstruction):
    """Floating point error (class II interrupt on the real machine); halts here."""


ADDRESS_MASK = (1 << 18) - 1
B_MASK = (1 << 19) - 1
MASK64 = (1 << 64) - 1


# ---------------------------------------------------------------------------
# Decoded instructions


@dataclass(frozen=True)
class Instruction:
    """A full-word instruction (Formats I, II, III)."""

    raw: int
    f: int
    a: int
    b: int
    y: int
    f2: int = 0   # bits 22-20 (Format II subfunction; same bits as k)
    i: int = 0
    s: int = 0
    k: int = 0    # bits 22-20 (Format I operand interpretation)
    f3: int = 0   # bits 22-21 (Format III)
    z: int = 0    # bit 20 (Format III, must be zero)

    @property
    def sy(self) -> int:
        """Bits 15-0, the 16-bit constant field."""
        return self.raw & 0xFFFF

    @property
    def ak(self) -> int:
        """a and k together: a bit number (BZ/BS/BC) or CMR address (LCT...)."""
        return (self.a << 3) | self.k


@dataclass(frozen=True)
class HalfInstruction:
    """A halfword instruction (Format IV A / IV B)."""

    raw: int
    f: int
    a: int
    f4: int
    b: int
    i: int
    m: int

    @property
    def af4(self) -> int:
        return (self.a << 3) | self.f4


def _field(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def decode(word: int) -> Instruction:
    word &= MASK
    k = _field(word, 22, 20)
    return Instruction(
        raw=word,
        f=_field(word, 31, 26),
        a=_field(word, 25, 23),
        b=_field(word, 19, 17),
        y=_field(word, 12, 0),
        f2=k,
        i=_field(word, 16, 16),
        s=_field(word, 15, 13),
        k=k,
        f3=_field(word, 22, 21),
        z=_field(word, 20, 20),
    )


def decode_half(half: int) -> HalfInstruction:
    half &= 0xFFFF
    return HalfInstruction(
        raw=half,
        f=_field(half, 15, 10),
        a=_field(half, 9, 7),
        f4=_field(half, 6, 4),
        b=_field(half, 3, 1),
        i=half & 1,
        m=_field(half, 6, 0),
    )


def is_half_opcode(f: int) -> bool:
    return f >= 0o60


# ---------------------------------------------------------------------------
# Encoders


def _check3(**fields: int) -> None:
    for name, value in fields.items():
        if not 0 <= value < 8:
            raise ValueError(f"{name} field must fit in 3 bits")


def encode_format_i(code: int, a: int = 0, b: int = 0, y: int = 0,
                    k: int = 3, i: int = 0, s: int = 0) -> int:
    """Encode Format I: f | a | k | b | i | s | y.

    k defaults to 3 (whole word). With k=0 the operand is the 16-bit constant
    in bits 15-0: pass it as ``y`` (up to 0o177777) with s=0 and i=0.
    """
    if not 0 <= code < 64:
        raise ValueError("function code must fit in 6 bits")
    _check3(a=a, b=b, s=s, k=k)
    if i not in (0, 1):
        raise ValueError("indirect bit must be 0 or 1")
    if k == 0:
        if s or i or not 0 <= y <= 0xFFFF:
            raise ValueError("k=0 constant must fit in 16 bits (sy) with i=0")
        low = y
    else:
        if not 0 <= y < (1 << 13):
            raise ValueError("Format I y must fit in 13 bits")
        low = (i << 16) | (s << 13) | y
    return (code << 26) | (a << 23) | (k << 20) | (b << 17) | low


def encode_format_ii(f: int, a: int, f2: int, b: int = 0, indirect: int = 0,
                     s: int = 0, y: int = 0, sy: int | None = None) -> int:
    """Encode Format II: f | a | f2 | b | i | s | y (or a 16-bit ``sy``)."""
    if not 0 <= f < 64:
        raise ValueError("function code must fit in 6 bits")
    _check3(a=a, f2=f2, b=b, s=s)
    if indirect not in (0, 1):
        raise ValueError("indirect bit must be 0 or 1")
    if sy is not None:
        if not 0 <= sy <= 0xFFFF:
            raise ValueError("sy must fit in 16 bits")
        low = sy
    else:
        if not 0 <= y < (1 << 13):
            raise ValueError("Format II y must fit in 13 bits")
        low = (indirect << 16) | (s << 13) | y
    return (f << 26) | (a << 23) | (f2 << 20) | (b << 17) | low


def encode_format_iii(f: int, a: int, f3: int, b: int = 0, i: int = 0,
                      s: int = 0, y: int = 0, sy: int | None = None) -> int:
    """Encode Format III: f | a | f3 | z=0 | b | i | s | y (or a 16-bit ``sy``)."""
    if f not in (0o50, 0o51, 0o52, 0o53):
        raise ValueError("Format III function codes are 50-53")
    _check3(a=a, b=b, s=s)
    if not 0 <= f3 < 4:
        raise ValueError("f3 must fit in 2 bits")
    if sy is not None:
        if not 0 <= sy <= 0xFFFF:
            raise ValueError("sy must fit in 16 bits")
        low = sy
    else:
        if not 0 <= y < (1 << 13):
            raise ValueError("Format III y must fit in 13 bits")
        low = (i << 16) | (s << 13) | y
    return (f << 26) | (a << 23) | (f3 << 21) | (b << 17) | low


def encode_format_iv_a(f: int, a: int = 0, f4: int = 0, b: int = 0, i: int = 0) -> int:
    """Encode a Format IV A halfword: f | a | f4 | b | i (16 bits)."""
    if not 0o60 <= f < 0o100:
        raise ValueError("Format IV function codes are 60-77")
    _check3(a=a, f4=f4, b=b)
    return (f << 10) | (a << 7) | (f4 << 4) | (b << 1) | (i & 1)


def encode_format_iv_b(f: int, a: int = 0, count: int | None = None,
                       by_b: int | None = None, by_a: int | None = None) -> int:
    """Encode a Format IV B shift halfword: shift by count, by (Bb) or by (Ab)."""
    if not 0o62 <= f <= 0o67:
        raise ValueError("Format IV B shift codes are 62-67")
    _check3(a=a)
    if count is not None:
        if not 0 <= count < 64:
            raise ValueError("shift count must be 0-63")
        m = count
    elif by_b is not None:
        _check3(b=by_b)
        m = 0b1000000 | (by_b << 1)
    elif by_a is not None:
        _check3(b=by_a)
        m = 0b1100000 | (by_a << 1)
    else:
        raise ValueError("give count, by_b or by_a")
    return (f << 10) | (a << 7) | m


HNO = encode_format_iv_a(0o74, 0, 3, 0)  # HLB B0, B0


def pack_halves(upper: int, lower_half: int = HNO) -> int:
    """Put two halfword instructions in one word (lower defaults to HNO)."""
    return ((upper & 0xFFFF) << 16) | (lower_half & 0xFFFF)


# ---------------------------------------------------------------------------
# Catalog lookup


def _a_matches(sel: str | None, a: int, i: int) -> bool:
    if sel is None:
        return True
    name, value = sel.split("=")
    field = a if name == "a" else i
    if "-" in value:
        lo, hi = value.split("-")
        return int(lo) <= field <= int(hi)
    return field == int(value)


_WORD_INDEX: dict[tuple[int, int | None], list[Entry]] = {}
_HALF_INDEX: dict[tuple[int, int | None], list[Entry]] = {}
for _entry in CATALOG:
    if _entry.fmt.startswith("IV"):
        _HALF_INDEX.setdefault((_entry.f, _entry.sub), []).append(_entry)
    else:
        _WORD_INDEX.setdefault((_entry.f, _entry.sub), []).append(_entry)


def lookup(inst: Instruction) -> Entry | None:
    """Catalog entry for a full-word instruction, or None if undefined."""
    if 0o01 <= inst.f <= 0o07:
        key = (inst.f, inst.f2)
    elif 0o50 <= inst.f <= 0o53:
        key = (inst.f, inst.f3)
    else:
        key = (inst.f, None)
    for entry in _WORD_INDEX.get(key, []):
        if _a_matches(entry.sel, inst.a, inst.i):
            return entry
    return None


def lookup_half(half: HalfInstruction) -> Entry | None:
    sub = half.f4 if half.f in (0o70, 0o71, 0o74, 0o77) else None
    for entry in _HALF_INDEX.get((half.f, sub), []):
        if _a_matches(entry.sel, half.a, half.i):
            return entry
    return None


# ---------------------------------------------------------------------------
# Operand addressing


def index_value(cpu: "CPU", b: int) -> int:
    """Lower 16 bits of Bb; b=0 means no indexing."""
    return lower(cpu.regs.b[b]) if b else 0


def _base(cpu: "CPU", s: int) -> int:
    return cpu.regs.s[s] & ADDRESS_MASK


def resolve_address(cpu: "CPU", b: int, s: int, y: int, i: int) -> int:
    """Y = y + (Bb) + (Ss), following indirect address words while i=1."""
    address = (y + index_value(cpu, b) + _base(cpu, s)) & ADDRESS_MASK
    depth = 0
    while i:
        depth += 1
        if depth > 64:
            raise IllegalInstruction("indirect addressing chain longer than 64")
        word = cpu.mem.read(address)
        c = word >> 30
        if c == 0b10:  # normal indirect: c | w | p | b | i | s | y
            width, position = _field(word, 29, 25), _field(word, 24, 20)
            if width or position:
                raise IllegalInstruction("partial-word indirect (w/p fields) not implemented")
            b, i, s, y = _field(word, 19, 17), _field(word, 16, 16), _field(word, 15, 13), \
                _field(word, 12, 0)
            address = (y + index_value(cpu, b) + _base(cpu, s)) & ADDRESS_MASK
        elif c == 0b00:  # special indirect: c | c1 | x | b | i | d
            c1, b, i, d = _field(word, 29, 29), _field(word, 19, 17), _field(word, 16, 16), \
                word & 0xFFFF
            if c1 == 0:
                address = (d + _base(cpu, b)) & ADDRESS_MASK
            else:
                b_value = cpu.regs.b[b] if b else 0
                address = (d + lower(b_value) + _base(cpu, (b_value >> 16) & 7)) & ADDRESS_MASK
        else:
            raise IllegalInstruction("character indirect addressing (c=01/11) not implemented")
    cpu.y = address
    return address


def effective_address(cpu: "CPU", inst: Instruction) -> int:
    return resolve_address(cpu, inst.b, inst.s, inst.y, inst.i)


def add16(x: int, y: int) -> int:
    """16-bit ones' complement add (subtractive adder, x + (-x) = +0)."""
    return subtract_bits(x, ~y, 16)


def constant_plus_b(cpu: "CPU", inst: Instruction) -> int:
    """sy + (Bb) as a 16-bit ones' complement sum (used by k=0, XS, JS, AEI...)."""
    return add16(inst.sy, index_value(cpu, inst.b))


def sign_extend_16(value: int) -> int:
    value &= 0xFFFF
    return value | 0xFFFF_0000 if value & 0x8000 else value


# k -> (shift, width, sign_extend) for k = 1..7 (Table 4-1)
K_FIELDS: dict[int, tuple[int, int, bool]] = {
    1: (0, 16, True),
    2: (16, 16, True),
    3: (0, 32, False),
    4: (0, 8, False),
    5: (8, 8, False),
    6: (16, 8, False),
    7: (24, 8, False),
}


def read_operand(cpu: "CPU", inst: Instruction) -> int:
    """Normal Read (memory to arithmetic), Table 4-1."""
    if inst.k == 0:
        return operand(cpu, sign_extend_16(constant_plus_b(cpu, inst)))
    shift, width, signed = K_FIELDS[inst.k]
    value = (cpu.mem.read(effective_address(cpu, inst)) >> shift) & ((1 << width) - 1)
    return operand(cpu, sign_extend_16(value) if signed else value)


def operand(cpu: "CPU", d: int, q: int = 0) -> int:
    """Record the operand just created in D (and Q, for a two-word operand)."""
    cpu.d, cpu.q = d & MASK, q & MASK
    return d


def require_memory_k(inst: Instruction) -> None:
    if inst.k == 0:
        raise IllegalInstruction(f"k=0 is not used for store/replace (opcode {inst.f:o})")


def write_word(cpu: "CPU", address: int, value: int) -> None:
    cpu.mem.write(address, value)
    cpu.last_store = value & MASK


def store_operand(cpu: "CPU", inst: Instruction, value: int) -> None:
    """Normal Store (arithmetic to memory), Table 4-1; other bits unchanged."""
    require_memory_k(inst)
    address = effective_address(cpu, inst)
    shift, width, _ = K_FIELDS[inst.k]
    field_mask = ((1 << width) - 1) << shift
    operand(cpu, value & ((1 << width) - 1))
    old = cpu.mem.read(address)
    write_word(cpu, address, (old & ~field_mask) | ((value << shift) & field_mask))


# ---------------------------------------------------------------------------
# Ones' complement arithmetic with the overflow designator


def add_od(cpu: "CPU", x: int, y: int) -> int:
    result = add(x, y)
    if not ((x ^ y) & SIGN) and ((result ^ x) & SIGN):
        cpu.overflow = True
    return result


def sub_od(cpu: "CPU", x: int, y: int) -> int:
    return add_od(cpu, x, negate(y))


def to_int64(high: int, low: int) -> int:
    value = ((high & MASK) << 32) | (low & MASK)
    return -((~value) & MASK64) if value >> 63 else value


def from_int64(value: int) -> tuple[int, int]:
    word = value & MASK64 if value >= 0 else (~(-value)) & MASK64
    return (word >> 32) & MASK, word & MASK


def add64_od(cpu: "CPU", x: int, y: int) -> int:
    """64-bit ones' complement add of raw 64-bit patterns (subtractive adder)."""
    total = subtract_bits(x, ~y, 64)
    if not ((x ^ y) >> 63) and ((total ^ x) >> 63):
        cpu.overflow = True
    return total


# ---------------------------------------------------------------------------
# Dispatch

WordHandler = Callable[["CPU", Instruction], None]
HalfHandler = Callable[["CPU", HalfInstruction], None]
WORD_HANDLERS: dict[str, WordHandler] = {}
HALF_HANDLERS: dict[str, HalfHandler] = {}


def handler(*mnemonics: str) -> Callable[[Callable], Callable]:
    """Register a handler for one or more catalog mnemonics."""

    def register(fn: Callable) -> Callable:
        for mnemonic in mnemonics:
            entry = BY_MNEMONIC[mnemonic]
            table = HALF_HANDLERS if entry.fmt.startswith("IV") else WORD_HANDLERS
            if mnemonic in table:
                raise ValueError(f"{mnemonic} already registered")
            table[mnemonic] = fn
        return fn

    return register


def _privilege(cpu: "CPU", entry: Entry, cmr_address: int | None = None) -> None:
    if entry.privileged in ("*", "**"):
        cpu.check_privileged(entry.mnemonic)
    elif entry.privileged == "check" and cmr_address is not None:
        if (cmr_address & 0o70) in (0o20, 0o60, 0o70):
            cpu.check_privileged(entry.mnemonic)


def execute_word(cpu: "CPU", word: int) -> Entry:
    """Execute one full-word instruction (P already points past it)."""
    inst = decode(word)
    entry = lookup(inst)
    if entry is None or entry.mnemonic not in WORD_HANDLERS:
        raise IllegalInstruction(f"opcode {inst.f:o} (word {word & MASK:011o}) is not defined")
    if entry.fmt == "III" and inst.z:
        raise IllegalInstruction(f"{entry.mnemonic}: z bit (20) must be zero")
    _privilege(cpu, entry, inst.ak if entry.mnemonic in ("LCT", "SCT") else None)
    WORD_HANDLERS[entry.mnemonic](cpu, inst)
    return entry


def execute_half(cpu: "CPU", half: int) -> Entry:
    """Execute one halfword instruction (Format IV)."""
    inst = decode_half(half)
    entry = lookup_half(inst) if is_half_opcode(inst.f) else None
    if entry is None or entry.mnemonic not in HALF_HANDLERS:
        raise IllegalInstruction(f"halfword {half & 0xFFFF:06o} is not a defined Format IV "
                                 "instruction")
    _privilege(cpu, entry, inst.af4 if entry.mnemonic in ("HSCT", "HLCT") else None)
    HALF_HANDLERS[entry.mnemonic](cpu, inst)
    return entry


# ---------------------------------------------------------------------------
# Disassembly


def _address_text(inst: Instruction) -> str:
    text = ("*" if inst.i else "") + f"{inst.y:o}"
    if inst.b:
        text += f",B{inst.b}"
    if inst.s:
        text += f",S{inst.s}"
    return text


def _sy_text(inst: Instruction) -> str:
    return f"={inst.sy:o}" + (f"+B{inst.b}" if inst.b else "")


_B_REGISTER_OPS = {"LB", "AB", "ANB", "SB", "CXI", "LBJ", "JBNZ"}
_NO_REGISTER_OPS = {"JNF", "JOF", "JNE", "JE", "JG", "JGE", "JLT", "JLE", "JNW", "JW",
                    "RJ", "J", "JL"}


def disassemble_word(word: int) -> str:
    inst = decode(word)
    entry = lookup(inst)
    if entry is None:
        return f"DATA {word & MASK:011o}"
    m = entry.mnemonic
    if m in ("BZ", "BS", "BC"):
        return f"{m} {inst.ak}, {_address_text(inst)}"
    if m in ("LCT", "LCI", "SCT", "SCI"):
        return f"{m} CMR{inst.ak:o}, {_address_text(inst)}"
    if m in ("XS", "IPI", "JS"):
        return f"{m} {_sy_text(inst)}"
    if m in ("AEI", "PEI", "LIM"):
        return f"{m} IOC{inst.a}, {_sy_text(inst)}"
    if m == "IO":
        return f"IO IOC{inst.a}, {_address_text(inst)}"
    if m == "RP":
        return f"RP {inst.a}, {_sy_text(inst)}"
    if m == "IR":
        return "IR"
    if m in ("RJC", "RJSC", "JC", "JSC"):
        return f"{m} {inst.a}, {_address_text(inst)}"
    if m in _NO_REGISTER_OPS:
        return f"{m} {_address_text(inst)}"
    if m == "LBMP":
        return f"LBMP S{inst.a}, {_address_text(inst)}"
    reg = "B" if m in _B_REGISTER_OPS else "A"
    if entry.fmt == "I":
        if inst.k == 0:
            return f"{m} {reg}{inst.a}, {_sy_text(inst)}"
        return f"{m} {reg}{inst.a}, {_address_text(inst)} k{inst.k}"
    return f"{m} {reg}{inst.a}, {_address_text(inst)}"


def disassemble_half(half: int) -> str:
    inst = decode_half(half)
    entry = lookup_half(inst) if is_half_opcode(inst.f) else None
    if entry is None:
        return f"DATA {half & 0xFFFF:06o}"
    m = entry.mnemonic
    if entry.fmt == "IV B":
        if inst.m & 0b1000000:
            source = ("A" if inst.m & 0b100000 else "B") + str((inst.m >> 1) & 7)
        else:
            source = str(inst.m & 0o77)
        return f"{m} A{inst.a}, {source}"
    if m == "HLB":
        return "HNO" if inst.a == 0 and inst.b == 0 else f"HLB B{inst.a}, B{inst.b}"
    if m == "HCB":
        return f"HCB B{inst.a}, B{inst.b}"
    if m in ("HSCT", "HSCI", "HLCT", "HLCI"):
        return f"{m} A{inst.b}, CMR{inst.af4:o}"
    if m in ("HSIM", "HSTC"):
        return f"{m} IOC{inst.a}, A{inst.b}"
    if m in ("HPI", "HAI", "HALT", "HWFI"):
        return m
    if m in ("HCP", "HDCP"):
        return f"{m} A{inst.a}"
    return f"{m} A{inst.a}, A{inst.b}"


def disassemble(word: int) -> str:
    """Disassemble one memory word (two halfwords if it holds Format IV)."""
    word &= MASK
    if is_half_opcode(word >> 26):
        return f"{disassemble_half(word >> 16)} ; {disassemble_half(word & 0xFFFF)}"
    return disassemble_word(word)
