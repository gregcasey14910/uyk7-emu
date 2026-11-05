"""Instruction formats and opcode dispatch table.

Placeholder. Field layouts and opcodes will come from the ISA reference.
Each handler takes (cpu, inst) and performs the instruction. Register a
handler with the @opcode decorator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from .word import MASK, add, bits, lower, sub

if TYPE_CHECKING:
    from .cpu import CPU


@dataclass(frozen=True)
class Instruction:
    raw: int
    f: int  # function code (opcode)
    a: int
    b: int
    y: int
    f2: int = 0
    i: int = 0
    s: int = 0
    a2: int = 0
    b2: int = 0
    y2: int = 0


def decode(word: int) -> Instruction:
    word &= MASK
    return Instruction(
        raw=word,
        f=bits(word, 31, 26),
        a=bits(word, 25, 22),
        b=bits(word, 21, 18),
        y=bits(word, 17, 0),
        f2=bits(word, 22, 20),
        i=bits(word, 16, 16),
        s=bits(word, 15, 13),
        a2=bits(word, 25, 23),
        b2=bits(word, 19, 17),
        y2=bits(word, 12, 0),
    )


def encode_format_i(code: int, a: int = 0, b: int = 0, y: int = 0) -> int:
    """Encode the first AN/UYK-7 Format I field layout implemented by this emulator."""
    if not 0 <= code < (1 << 6):
        raise ValueError("function code must fit in 6 bits")
    if not 0 <= a < 16 or not 0 <= b < 16:
        raise ValueError("A and B register selectors must fit in 4 bits")
    if not 0 <= y < (1 << 18):
        raise ValueError("Y/displacement must fit in 18 bits")
    return ((code & 0x3F) << 26) | ((a & 0xF) << 22) | ((b & 0xF) << 18) | y


def encode_format_ii(f: int, a: int, f2: int, b: int = 0, indirect: int = 0,
                     s: int = 0, y: int = 0) -> int:
    """Encode Format II: f | a | f2 | b | i | s | y."""
    if not 0 <= f < 64:
        raise ValueError("function code must fit in 6 bits")
    if not 0 <= a < 8 or not 0 <= f2 < 8:
        raise ValueError("Format II a and f2 fields must fit in 3 bits")
    if not 0 <= b < 8 or not 0 <= s < 8:
        raise ValueError("Format II b and s fields must fit in 3 bits")
    if indirect not in (0, 1):
        raise ValueError("indirect bit must be 0 or 1")
    if not 0 <= y < (1 << 13):
        raise ValueError("Format II Y/displacement must fit in 13 bits")
    return ((f & 0x3F) << 26) | ((a & 7) << 23) | ((f2 & 7) << 20) | \
        ((b & 7) << 17) | (indirect << 16) | ((s & 7) << 13) | y


REPERTOIRE_PAGE1: dict[int, str] = {
    0o15: "LLP",
    0o16: "NLP",
    0o17: "LLPN",
    0o20: "CNT",
    0o22: "XR",
    0o23: "XRL",
    0o24: "SLP",
    0o25: "SSUM",
    0o26: "SDIF",
    0o27: "DS",
    0o30: "ROR",
    0o31: "RSC",
    0o32: "RMS",
    0o33: "RXOR",
    0o34: "RALP",
    0o35: "RLP",
    0o36: "RNLP",
    0o37: "TSF",
    0o50: "DL",
    0o51: "DA",
    0o52: "DAN",
    0o53: "DC",
    0o54: "LBMP",
    0o60: "FA",
    0o61: "FAN",
    0o62: "FM",
    0o63: "FD",
    0o64: "FAR",
    0o65: "FANR",
    0o66: "FMR",
    0o67: "FDR",
    0o70: "XS",
    0o71: "AEI",
    0o72: "PEI",
    0o73: "LIM",
    0o74: "IO",
    0o75: "IR",
    0o76: "RP",
}

REPERTOIRE_PAGE2: dict[int, str] = {
    0o14: "AA", 0o15: "LSUM", 0o16: "LNA", 0o17: "LM",
    0o20: "LB", 0o21: "AB", 0o22: "ANB", 0o23: "SB",
    0o24: "SA", 0o25: "SXB", 0o26: "SNA", 0o27: "SM",
    0o32: "BS", 0o33: "RA", 0o34: "RI", 0o35: "RAN",
    0o36: "RD", 0o37: "M", 0o40: "D", 0o41: "BC",
    0o42: "CXI", 0o43: "C", 0o44: "CL", 0o45: "CM",
    0o46: "CG", 0o50: "JEP", 0o51: "JOP", 0o52: "DJZ",
    0o53: "DJNZ", 0o54: "LCT", 0o55: "LCI", 0o56: "LSS",
}


@dataclass(frozen=True)
class RepertoireIdentity:
    page: int
    format: str
    function: int
    subfunction: int | None = None
    selector: int | None = None
    mnemonic: str = ""


REPERTOIRE_IDENTITIES: dict[
    tuple[str, int, int | None, int | None], RepertoireIdentity
] = {}


def register_identity(
    page: int,
    format_name: str,
    function: int,
    mnemonic: str,
    subfunction: int | None = None,
    selector: int | None = None,
) -> RepertoireIdentity:
    identity = RepertoireIdentity(
        page=page,
        format=format_name,
        function=function,
        subfunction=subfunction,
        selector=selector,
        mnemonic=mnemonic,
    )
    key = (format_name, function, subfunction, selector)
    if key in REPERTOIRE_IDENTITIES:
        raise ValueError(f"opcode conflict: {identity}")
    REPERTOIRE_IDENTITIES[key] = identity
    return identity


# Format-specific identities make page-1/page-2 octal collisions unambiguous.
register_identity(2, "I", 0o14, "AA")
register_identity(1, "II", 0o01, "ALP", subfunction=4)
register_identity(2, "I", 0o15, "LSUM")
register_identity(2, "I", 0o16, "LNA")
register_identity(2, "I", 0o17, "LM")
register_identity(2, "I", 0o20, "LB")
register_identity(2, "I", 0o21, "AB")
register_identity(2, "I", 0o22, "ANB")
register_identity(2, "I", 0o23, "SB")
register_identity(2, "I", 0o24, "SA")
register_identity(2, "I", 0o25, "SXB")
register_identity(2, "I", 0o26, "SNA")
register_identity(2, "I", 0o27, "SM")
register_identity(2, "I", 0o32, "BS")
register_identity(2, "I", 0o33, "RA")
register_identity(2, "I", 0o34, "RI")
register_identity(2, "I", 0o35, "RAN")
register_identity(2, "I", 0o36, "RD")
register_identity(2, "I", 0o37, "M")
register_identity(2, "I", 0o40, "D")
register_identity(2, "I", 0o41, "BC")
register_identity(2, "I", 0o42, "CXI")
register_identity(2, "I", 0o43, "C")
register_identity(2, "I", 0o44, "CL")
register_identity(2, "I", 0o45, "CM")
register_identity(2, "I", 0o46, "CG")
register_identity(2, "I", 0o50, "JEP")
register_identity(2, "I", 0o51, "JOP")
register_identity(2, "I", 0o52, "DJZ")
register_identity(2, "I", 0o53, "DJNZ")
register_identity(2, "III", 0o51, "JP", selector=0)
register_identity(2, "III", 0o51, "JN", selector=1)
register_identity(2, "III", 0o51, "JZ", selector=2)
register_identity(2, "III", 0o51, "JNZ", selector=3)
register_identity(2, "I", 0o520, "LBJ")
register_identity(2, "I", 0o521, "JBNZ")
register_identity(2, "I", 0o522, "JS")
register_identity(2, "I", 0o523, "JL")
register_identity(2, "III", 0o53, "JNF", selector=0)
register_identity(2, "III", 0o53, "JOF", selector=1)
for selector, mnemonic in enumerate(
    ("JNE", "JE", "JG", "JGE", "JLT", "JLE", "JNW", "JW")
):
    register_identity(2, "III", 0o53, mnemonic, selector=selector + 2)
register_identity(2, "I", 0o54, "LCT")
register_identity(2, "I", 0o55, "LCI")


def disassemble(word: int) -> str:
    """Return a compact assembly-style representation of one Format I word."""
    inst = decode(word)
    if inst.f == 0o01 and inst.f2 == 4:
        return f"ALP A{inst.a2}, {inst.y2:o}"
    if inst.f == 0o14:
        return f"AA A{inst.a}, {inst.y:o}"
    if inst.f == 0o10:
        return f"LA A{inst.a}, {inst.y:o}"
    if inst.f == 0o11:
        return f"LXB A{inst.a}, B{inst.b}, {inst.y:o}"
    if inst.f == 0o12:
        return f"LDIF A{inst.a}, {inst.y:o}"
    if inst.f == 0o13:
        return f"ANA A{inst.a}, {inst.y:o}"

    mnemonic = REPERTOIRE_PAGE1.get(inst.f)
    if mnemonic is None:
        mnemonic = getattr(DISPATCH.get(inst.f), "mnemonic", None)
    if mnemonic:
        return f"{mnemonic} {word:011o}"
    return f"DATA {word:011o}"


Handler = Callable[["CPU", Instruction], None]
DISPATCH: dict[int, Handler] = {}
FORMAT_II_DISPATCH: dict[tuple[int, int], Handler] = {}


def opcode(code: int, mnemonic: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        if code in DISPATCH:
            raise ValueError(f"opcode {code:o} already registered")
        fn.mnemonic = mnemonic  # type: ignore[attr-defined]
        DISPATCH[code] = fn
        return fn

    return register


def format_ii_opcode(f: int, f2: int, mnemonic: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        key = (f, f2)
        if key in FORMAT_II_DISPATCH:
            raise ValueError(f"Format II opcode {f:o},{f2:o} already registered")
        fn.mnemonic = mnemonic  # type: ignore[attr-defined]
        FORMAT_II_DISPATCH[key] = fn
        return fn

    return register


@format_ii_opcode(0o01, 4, "ALP")
def add_logical_product(cpu: "CPU", inst: Instruction) -> None:
    operand = cpu.mem.read(inst.y2)
    destination = inst.a2 & 0x7
    cpu.regs.a[destination] = add(
        cpu.regs.a[destination],
        cpu.regs.a[destination] & operand,
    )


def _operand_address(cpu: "CPU", inst: Instruction) -> int:
    if inst.i:
        b_value = cpu.regs.b[inst.b & 0xF] if inst.b < 16 else 0
        s_value = cpu.regs.s[inst.s & 0xF] if inst.s < 16 else 0
        return (inst.y + (b_value & MASK) + (s_value & MASK)) & MASK
    return inst.y


@opcode(0o10, "LA")
def load_a(cpu: "CPU", inst: Instruction) -> None:
    """Load memory operand Y into accumulator A."""
    cpu.regs.a[inst.a] = cpu.mem.read(_operand_address(cpu, inst))


@opcode(0o11, "LXB")
def load_a_and_index_b(cpu: "CPU", inst: Instruction) -> None:
    """Load memory operand Y into accumulator A, then increment index register B."""
    cpu.regs.a[inst.a] = cpu.mem.read(_operand_address(cpu, inst))
    cpu.regs.b[inst.b] = (cpu.regs.b[inst.b] + 1) & MASK


@opcode(0o12, "LDIF")
def load_difference(cpu: "CPU", inst: Instruction) -> None:
    """Load Y - (A_a) into A_(a+1), preserving accumulator A_a."""
    original = cpu.regs.a[inst.a]
    operand = cpu.mem.read(_operand_address(cpu, inst))
    cpu.regs.a[(inst.a + 1) & 0xF] = sub(operand, original)


@opcode(0o13, "ANA")
def subtract_a(cpu: "CPU", inst: Instruction) -> None:
    """Subtract memory operand Y from accumulator A and store in the same accumulator."""
    cpu.regs.a[inst.a] = sub(
        cpu.regs.a[inst.a],
        cpu.mem.read(_operand_address(cpu, inst)),
    )


@opcode(0o14, "AA")
def add_a(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[inst.a] = add(
        cpu.regs.a[inst.a],
        cpu.mem.read(_operand_address(cpu, inst)),
    )


@opcode(0o15, "LLP")
def load_logical_product(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[inst.a] = (
        cpu.mem.read(_operand_address(cpu, inst)) & cpu.regs.a[inst.a]
    )


@opcode(0o16, "NLP")
def subtract_logical_product(cpu: "CPU", inst: Instruction) -> None:
    product = cpu.mem.read(_operand_address(cpu, inst)) & cpu.regs.a[inst.a]
    cpu.regs.a[(inst.a + 1) & 0xF] = sub(
        cpu.regs.a[(inst.a + 1) & 0xF], product
    )


@opcode(0o17, "LLPN")
def load_logical_product_next(cpu: "CPU", inst: Instruction) -> None:
    product = cpu.mem.read(_operand_address(cpu, inst)) & cpu.regs.a[inst.a]
    cpu.regs.a[(inst.a + 1) & 0xF] = product


@opcode(0o20, "CNT")
def count_ones(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[inst.a] = cpu.mem.read(_operand_address(cpu, inst)).bit_count()


@opcode(0o22, "XR")
def execute_remote(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.p = inst.y


@opcode(0o23, "XRL")
def execute_remote_lower(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.p = lower(inst.y)


@opcode(0o24, "SLP")
def store_logical_product(cpu: "CPU", inst: Instruction) -> None:
    value = cpu.regs.a[inst.a] & cpu.regs.a[(inst.a + 1) & 0xF]
    cpu.mem.write(_operand_address(cpu, inst), value)


@opcode(0o25, "SSUM")
def store_sum(cpu: "CPU", inst: Instruction) -> None:
    value = add(cpu.regs.a[inst.a], cpu.regs.a[(inst.a + 1) & 0xF])
    cpu.mem.write(_operand_address(cpu, inst), value)


@opcode(0o26, "SDIF")
def store_difference(cpu: "CPU", inst: Instruction) -> None:
    value = sub(cpu.regs.a[(inst.a + 1) & 0xF], cpu.regs.a[inst.a])
    cpu.mem.write(_operand_address(cpu, inst), value)


@opcode(0o27, "DS")
def double_store_a(cpu: "CPU", inst: Instruction) -> None:
    cpu.mem.write(_operand_address(cpu, inst), cpu.regs.a[(inst.a + 1) & 0xF])
    cpu.mem.write(_operand_address(cpu, inst) + 1, cpu.regs.a[inst.a])


@opcode(0o30, "ROR")
def replace_inclusive_or(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = cpu.regs.a[inst.a] | cpu.mem.read(address)
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@opcode(0o31, "RSC")
def replace_selective_clear(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = cpu.regs.a[inst.a] & ~cpu.mem.read(address)
    cpu.regs.a[inst.a] = value & MASK
    cpu.mem.write(address, value)


@opcode(0o32, "RMS")
def replace_selective_substitute(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    memory = cpu.mem.read(address)
    value = (memory & ~cpu.regs.a[inst.a]) | (cpu.regs.a[inst.a] & memory)
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@opcode(0o33, "RXOR")
def replace_exclusive_or(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = cpu.regs.a[inst.a] ^ cpu.mem.read(address)
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@opcode(0o34, "RALP")
def replace_add_logical_product(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = add(cpu.regs.a[inst.a], cpu.regs.a[inst.a] & cpu.mem.read(address))
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@opcode(0o35, "RLP")
def replace_logical_product(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = cpu.regs.a[inst.a] & cpu.mem.read(address)
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@opcode(0o36, "RNLP")
def replace_subtract_logical_product(cpu: "CPU", inst: Instruction) -> None:
    address = _operand_address(cpu, inst)
    value = sub(cpu.regs.a[inst.a], cpu.regs.a[inst.a] & cpu.mem.read(address))
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)
