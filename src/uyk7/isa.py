"""Instruction formats, operand interpretation and opcode dispatch.

Field layouts and the k-designator table follow the AN/UYK-7 Repertoire of
Instructions card (May 1971), page 6 ("Instruction Word Formats" and
"Format I Instruction k-Field Interpretation").

Format I   31-26 f | 25-23 a | 22-20 k  | 19-17 b | 16 i | 15-13 s | 12-0 y
Format II  31-26 f | 25-23 a | 22-20 f2 | 19-17 b | 16 i | 15-13 s | 12-0 y

Operand address Y = y + (Bb) + (Ss). Only the lower 16 bits of a B register
take part in indexing; B0 does not exist, so b=0 means "no indexing".
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from .word import MASK, add, is_negative, lower, negate, sub, to_int, to_word

if TYPE_CHECKING:
    from .cpu import CPU


class IllegalInstruction(Exception):
    pass


ADDRESS_MASK = (1 << 18) - 1
B_MASK = (1 << 19) - 1


@dataclass(frozen=True)
class Instruction:
    raw: int
    f: int  # function code (opcode)
    a: int  # accumulator / register designator, bits 25-23
    b: int  # index register designator, bits 19-17
    y: int  # operand address displacement, bits 12-0
    f2: int = 0  # Format II subfunction, bits 22-20 (same bits as k)
    i: int = 0  # indirect bit
    s: int = 0  # base register designator, bits 15-13
    a2: int = 0  # aliases kept for older callers: a2=a, b2=b, y2=y
    b2: int = 0
    y2: int = 0
    k: int = 0  # Format I operand interpretation, bits 22-20

    @property
    def sy(self) -> int:
        """Bits 15-0: the 16-bit constant used when k=0."""
        return self.raw & 0xFFFF


def _field(word: int, hi: int, lo: int) -> int:
    return (word >> lo) & ((1 << (hi - lo + 1)) - 1)


def decode(word: int) -> Instruction:
    word &= MASK
    a = _field(word, 25, 23)
    b = _field(word, 19, 17)
    y = _field(word, 12, 0)
    k = _field(word, 22, 20)
    return Instruction(
        raw=word,
        f=_field(word, 31, 26),
        a=a,
        b=b,
        y=y,
        f2=k,
        i=_field(word, 16, 16),
        s=_field(word, 15, 13),
        a2=a,
        b2=b,
        y2=y,
        k=k,
    )


def encode_format_i(code: int, a: int = 0, b: int = 0, y: int = 0,
                    k: int = 3, i: int = 0, s: int = 0) -> int:
    """Encode Format I: f | a | k | b | i | s | y.

    k defaults to 3 (whole word from memory). With k=0 the operand is the
    16-bit constant formed by s and y; pass the constant as ``y`` (up to
    0o177777) and leave ``s`` at 0.
    """
    if not 0 <= code < 64:
        raise ValueError("function code must fit in 6 bits")
    if not 0 <= a < 8 or not 0 <= b < 8 or not 0 <= s < 8 or not 0 <= k < 8:
        raise ValueError("a, b, s and k fields must fit in 3 bits")
    if i not in (0, 1):
        raise ValueError("indirect bit must be 0 or 1")
    if k == 0:
        if s or not 0 <= y <= 0xFFFF:
            raise ValueError("k=0 constant must fit in 16 bits (sy)")
        if i:
            raise ValueError("k=0 constant occupies bit 15; i must be 0")
        low = y
    else:
        if not 0 <= y < (1 << 13):
            raise ValueError("Format I y must fit in 13 bits")
        low = (i << 16) | (s << 13) | y
    return (code << 26) | (a << 23) | (k << 20) | (b << 17) | low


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


# Page 1 of the card. The printed code "01 5" means f=01, f2=5, which reads
# as the octal key 0o15 here: key = (f << 3) | f2. These are Format II.
REPERTOIRE_PAGE1: dict[int, str] = {
    0o10: "OR",
    0o11: "SC",
    0o12: "MS",
    0o13: "XOR",
    0o14: "ALP",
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
}

# Format I instructions (page 1 bottom and page 2 of the card), keyed by f.
FORMAT_I_MNEMONICS: dict[int, str] = {
    0o10: "LA", 0o11: "LXB", 0o12: "LDIF", 0o13: "ANA",
    0o14: "AA", 0o15: "LSUM", 0o16: "LNA", 0o17: "LM",
    0o20: "LB", 0o21: "AB", 0o22: "ANB", 0o23: "SB",
    0o24: "SA", 0o25: "SXB", 0o26: "SNA", 0o27: "SM",
    0o32: "BZ", 0o33: "BS", 0o34: "RA", 0o35: "RI",
    0o36: "RAN", 0o37: "RD", 0o40: "M", 0o41: "D",
    0o42: "BC", 0o43: "CXI", 0o44: "C", 0o45: "CL",
    0o46: "CM", 0o47: "CG", 0o54: "LCT", 0o55: "LCI",
}

# Kept for callers that used the old name; same contents minus page-1 codes.
REPERTOIRE_PAGE2: dict[int, str] = {
    f: m for f, m in FORMAT_I_MNEMONICS.items() if f >= 0o14
}

# Format I instructions whose a field names a B register.
_B_REGISTER_OPS = {0o20, 0o21, 0o22, 0o23, 0o43}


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


for _key, _mnemonic in REPERTOIRE_PAGE1.items():
    register_identity(1, "II", _key >> 3, _mnemonic, subfunction=_key & 7)
for _f, _mnemonic in FORMAT_I_MNEMONICS.items():
    register_identity(1 if _f < 0o14 else 2, "I", _f, _mnemonic)
for _f2, _mnemonic in enumerate(("JEP", "JOP", "DJZ", "DJNZ")):
    register_identity(2, "III", 0o50, _mnemonic, subfunction=_f2)
for _f2, _mnemonic in enumerate(("JP", "JN", "JZ", "JNZ")):
    register_identity(2, "III", 0o51, _mnemonic, subfunction=_f2)
for _f2, _mnemonic in enumerate(("LBJ", "JBNZ", "JS", "JL")):
    register_identity(2, "III", 0o52, _mnemonic, subfunction=_f2)


# ---------------------------------------------------------------------------
# Disassembly


def _address_text(inst: Instruction) -> str:
    text = f"{inst.y:o}"
    if inst.b:
        text += f",B{inst.b}"
    if inst.s:
        text += f",S{inst.s}"
    if inst.i:
        text += ",*"
    return text


def disassemble(word: int) -> str:
    """Return an assembly-style representation of one instruction word."""
    inst = decode(word)

    if inst.f < 0o10:
        mnemonic = REPERTOIRE_PAGE1.get((inst.f << 3) | inst.f2)
        if mnemonic:
            return f"{mnemonic} A{inst.a}, {_address_text(inst)}"
        return f"DATA {word:011o}"

    mnemonic = FORMAT_I_MNEMONICS.get(inst.f)
    if mnemonic:
        reg = "B" if inst.f in _B_REGISTER_OPS else "A"
        if inst.k == 0:
            operand = f"={inst.sy:o}"
            if inst.b:
                operand += f"+B{inst.b}"
            return f"{mnemonic} {reg}{inst.a}, {operand}"
        return f"{mnemonic} {reg}{inst.a}, {_address_text(inst)} k{inst.k}"

    return f"DATA {word:011o}"


# ---------------------------------------------------------------------------
# Operand addressing and k-field interpretation


def _index(cpu: "CPU", b: int) -> int:
    """Lower 16 bits of Bb; b=0 means no indexing (there is no B0)."""
    return lower(cpu.regs.b[b]) if b else 0


def effective_address(cpu: "CPU", inst: Instruction) -> int:
    """Y = y + (Bb) + (Ss)."""
    if inst.i:
        raise IllegalInstruction("indirect addressing (i=1) is not implemented yet")
    return (inst.y + _index(cpu, inst.b) + (cpu.regs.s[inst.s] & ADDRESS_MASK)) \
        & ADDRESS_MASK


def _sign_extend_16(value: int) -> int:
    value &= 0xFFFF
    return value | 0xFFFF_0000 if value & 0x8000 else value


def _add16(x: int, y: int) -> int:
    """16-bit ones' complement add with end-around carry."""
    total = (x & 0xFFFF) + (y & 0xFFFF)
    if total > 0xFFFF:
        total = (total + 1) & 0xFFFF
    return total


# k -> (shift, width, sign_extend) for k = 1..7
_K_FIELDS: dict[int, tuple[int, int, bool]] = {
    1: (0, 16, True),    # Y 15-0  -> A 15-0, sign extended
    2: (16, 16, True),   # Y 31-16 -> A 15-0, sign extended
    3: (0, 32, False),   # Y 31-0  -> A 31-0
    4: (0, 8, False),    # Y 7-0   -> A 7-0, zero extended
    5: (8, 8, False),    # Y 15-8  -> A 7-0, zero extended
    6: (16, 8, False),   # Y 23-16 -> A 7-0, zero extended
    7: (24, 8, False),   # Y 31-24 -> A 7-0, zero extended
}


def read_operand(cpu: "CPU", inst: Instruction) -> int:
    """Memory-to-arithmetic operand (Read column of the k-field table)."""
    if inst.k == 0:
        # sy sign extended + (Bb) -> A 15-0, sign extended
        return _sign_extend_16(_add16(inst.sy, _index(cpu, inst.b)))
    shift, width, signed = _K_FIELDS[inst.k]
    value = (cpu.mem.read(effective_address(cpu, inst)) >> shift) & ((1 << width) - 1)
    if signed:
        return _sign_extend_16(value)
    return value


def _require_memory_k(inst: Instruction) -> None:
    if inst.k == 0:
        raise IllegalInstruction(
            f"k=0 is not used for store/replace (opcode {inst.f:o})"
        )


def store_operand(cpu: "CPU", inst: Instruction, value: int) -> None:
    """Arithmetic-to-memory store (Store column); unselected bits unchanged."""
    _require_memory_k(inst)
    address = effective_address(cpu, inst)
    shift, width, _ = _K_FIELDS[inst.k]
    if inst.k in (1, 4):
        source_width = width
    elif inst.k == 2:
        source_width = 16  # A 15-0 -> Y 31-16
    elif inst.k == 3:
        source_width = 32
    else:
        source_width = 8   # A 7-0 -> selected byte
    field_mask = ((1 << source_width) - 1) << shift
    old = cpu.mem.read(address)
    new = (old & ~field_mask) | ((value << shift) & field_mask)
    cpu.mem.write(address, new)


def _replace(cpu: "CPU", inst: Instruction, compute: Callable[[int], int],
             destination: int) -> None:
    """Replace instructions: read with k, compute, store to Y and A."""
    _require_memory_k(inst)
    result = compute(read_operand(cpu, inst)) & MASK
    store_operand(cpu, inst, result)
    cpu.regs.a[destination] = result


def _next(a: int) -> int:
    return (a + 1) & 7


def _increment_b(cpu: "CPU", b: int) -> None:
    """Bb + 1 -> Bb on the lower 16 bits; the upper 3 bits are kept."""
    value = cpu.regs.b[b]
    cpu.regs.b[b] = (value & ~0xFFFF & B_MASK) | ((value + 1) & 0xFFFF)


def _magnitude(word: int) -> int:
    return negate(word) if is_negative(word) else word & MASK


# ---------------------------------------------------------------------------
# Dispatch tables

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


def page1(code: int, mnemonic: str) -> Callable[[Handler], Handler]:
    """Register a page-1 instruction by its printed code, e.g. 0o15 = f01/f2 5."""
    return format_ii_opcode(code >> 3, code & 7, mnemonic)


# ---------------------------------------------------------------------------
# Format I instructions (k-field operand interpretation)


@opcode(0o10, "LA")
def load_a(cpu: "CPU", inst: Instruction) -> None:
    """Y -> Aa"""
    cpu.regs.a[inst.a] = read_operand(cpu, inst)


@opcode(0o11, "LXB")
def load_a_and_index_b(cpu: "CPU", inst: Instruction) -> None:
    """Y -> Aa; (Bb) + 1 -> Bb"""
    cpu.regs.a[inst.a] = read_operand(cpu, inst)
    _increment_b(cpu, inst.b)


@opcode(0o12, "LDIF")
def load_difference(cpu: "CPU", inst: Instruction) -> None:
    """Y - (Aa) -> Aa+1; (Aa) unchanged"""
    cpu.regs.a[_next(inst.a)] = sub(read_operand(cpu, inst), cpu.regs.a[inst.a])


@opcode(0o13, "ANA")
def subtract_a(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) - Y -> Aa"""
    cpu.regs.a[inst.a] = sub(cpu.regs.a[inst.a], read_operand(cpu, inst))


@opcode(0o14, "AA")
def add_a(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) + Y -> Aa"""
    cpu.regs.a[inst.a] = add(cpu.regs.a[inst.a], read_operand(cpu, inst))


@opcode(0o15, "LSUM")
def load_sum(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) + Y -> Aa+1; (Aa) unchanged"""
    cpu.regs.a[_next(inst.a)] = add(cpu.regs.a[inst.a], read_operand(cpu, inst))


@opcode(0o16, "LNA")
def load_negative(cpu: "CPU", inst: Instruction) -> None:
    """Y' -> Aa"""
    cpu.regs.a[inst.a] = negate(read_operand(cpu, inst))


@opcode(0o17, "LM")
def load_magnitude(cpu: "CPU", inst: Instruction) -> None:
    """|Y| -> Aa"""
    cpu.regs.a[inst.a] = _magnitude(read_operand(cpu, inst))


@opcode(0o20, "LB")
def load_b(cpu: "CPU", inst: Instruction) -> None:
    """Y -> Ba"""
    cpu.regs.b[inst.a] = read_operand(cpu, inst) & B_MASK


@opcode(0o21, "AB")
def add_b(cpu: "CPU", inst: Instruction) -> None:
    """(Ba) + Y -> Ba; Ba zero extended (result kept in the lower 16 bits)"""
    value = cpu.regs.b[inst.a]
    total = add(lower(value), read_operand(cpu, inst))
    cpu.regs.b[inst.a] = (value & ~0xFFFF & B_MASK) | lower(total)


@opcode(0o22, "ANB")
def subtract_b(cpu: "CPU", inst: Instruction) -> None:
    """(Ba) - Y -> Ba; Ba zero extended (result kept in the lower 16 bits)"""
    value = cpu.regs.b[inst.a]
    total = sub(lower(value), read_operand(cpu, inst))
    cpu.regs.b[inst.a] = (value & ~0xFFFF & B_MASK) | lower(total)


@opcode(0o23, "SB")
def store_b(cpu: "CPU", inst: Instruction) -> None:
    """(Ba) -> Y"""
    store_operand(cpu, inst, cpu.regs.b[inst.a] & B_MASK)


@opcode(0o24, "SA")
def store_a(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) -> Y"""
    store_operand(cpu, inst, cpu.regs.a[inst.a])


@opcode(0o25, "SXB")
def store_a_and_index_b(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) -> Y; (Bb) + 1 -> Bb"""
    store_operand(cpu, inst, cpu.regs.a[inst.a])
    _increment_b(cpu, inst.b)


@opcode(0o26, "SNA")
def store_negative(cpu: "CPU", inst: Instruction) -> None:
    """(Aa)' -> Y"""
    store_operand(cpu, inst, negate(cpu.regs.a[inst.a]))


@opcode(0o27, "SM")
def store_magnitude(cpu: "CPU", inst: Instruction) -> None:
    """|(Aa)| -> Y"""
    store_operand(cpu, inst, _magnitude(cpu.regs.a[inst.a]))


@opcode(0o34, "RA")
def replace_add(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) + Y -> Aa+1 & Y; (Aa) unchanged"""
    _replace(cpu, inst, lambda y: add(cpu.regs.a[inst.a], y), _next(inst.a))


@opcode(0o35, "RI")
def replace_increment(cpu: "CPU", inst: Instruction) -> None:
    """Y + 1 -> Aa & Y"""
    _replace(cpu, inst, lambda y: add(y, 1), inst.a)


@opcode(0o36, "RAN")
def replace_subtract(cpu: "CPU", inst: Instruction) -> None:
    """Y - (Aa) -> Aa+1 & Y; (Aa) unchanged"""
    _replace(cpu, inst, lambda y: sub(y, cpu.regs.a[inst.a]), _next(inst.a))


@opcode(0o37, "RD")
def replace_decrement(cpu: "CPU", inst: Instruction) -> None:
    """Y - 1 -> Aa & Y"""
    _replace(cpu, inst, lambda y: sub(y, 1), inst.a)


@opcode(0o40, "M")
def multiply_a(cpu: "CPU", inst: Instruction) -> None:
    """(Aa) * Y -> Aa+1, Aa  (Aa = most significant, Aa+1 = least)"""
    product = to_int(cpu.regs.a[inst.a]) * to_int(read_operand(cpu, inst))
    double = product & ((1 << 64) - 1) if product >= 0 else (~(-product)) & ((1 << 64) - 1)
    cpu.regs.a[inst.a] = (double >> 32) & MASK
    cpu.regs.a[_next(inst.a)] = double & MASK


@opcode(0o41, "D")
def divide_a(cpu: "CPU", inst: Instruction) -> None:
    """(Aa, Aa+1) / Y -> Aa; remainder -> Aa+1. Overflow leaves A unchanged."""
    high = cpu.regs.a[inst.a]
    low = cpu.regs.a[_next(inst.a)]
    double = (high << 32) | low
    if double >> 63:
        dividend = -((~double) & ((1 << 64) - 1))
    else:
        dividend = double
    divisor = to_int(read_operand(cpu, inst))
    if divisor == 0:
        cpu.overflow = True
        return
    quotient = abs(dividend) // abs(divisor)
    remainder = abs(dividend) % abs(divisor)
    if (dividend < 0) != (divisor < 0):
        quotient = -quotient
    if dividend < 0:
        remainder = -remainder
    if abs(quotient) >= (1 << 31):
        cpu.overflow = True
        return
    cpu.regs.a[inst.a] = to_word(quotient)
    cpu.regs.a[_next(inst.a)] = to_word(remainder)


@opcode(0o43, "CXI")
def compare_index_increment(cpu: "CPU", inst: Instruction) -> None:
    """If (Ba) >= Y: CD outside, 0 -> Ba. If (Ba) < Y: CD within, (Ba)+1 -> Ba."""
    operand = to_int(read_operand(cpu, inst))
    if lower(cpu.regs.b[inst.a]) >= operand:
        cpu.within_limits = False
        cpu.regs.b[inst.a] &= ~0xFFFF & B_MASK
    else:
        cpu.within_limits = True
        _increment_b(cpu, inst.a)


@opcode(0o44, "C")
def compare(cpu: "CPU", inst: Instruction) -> None:
    """Compare (Aa) with Y, set the CD."""
    cpu.set_signed_compare(to_int(cpu.regs.a[inst.a]), to_int(read_operand(cpu, inst)))


@opcode(0o45, "CL")
def compare_limits(cpu: "CPU", inst: Instruction) -> None:
    """If (Aa+1) >= Y >= (Aa), set CD within."""
    cpu.set_limits(
        to_int(cpu.regs.a[inst.a]),
        to_int(cpu.regs.a[_next(inst.a)]),
        to_int(read_operand(cpu, inst)),
    )


@opcode(0o46, "CM")
def compare_masked(cpu: "CPU", inst: Instruction) -> None:
    """Compare (Aa+1) AND Y with (Aa), set the CD."""
    cpu.set_compare(cpu.regs.a[_next(inst.a)] & read_operand(cpu, inst),
                    cpu.regs.a[inst.a])


@opcode(0o47, "CG")
def compare_gated(cpu: "CPU", inst: Instruction) -> None:
    """Compare |Y - (Aa)| to (Aa+1), set the CD."""
    difference = _magnitude(sub(read_operand(cpu, inst), cpu.regs.a[inst.a]))
    cpu.set_signed_compare(to_int(difference), to_int(cpu.regs.a[_next(inst.a)]))


# ---------------------------------------------------------------------------
# Page-1 Format II instructions (whole-word operands, no k field)


def _word(cpu: "CPU", inst: Instruction) -> int:
    return cpu.mem.read(effective_address(cpu, inst))


@page1(0o14, "ALP")
def add_logical_product(cpu: "CPU", inst: Instruction) -> None:
    operand = _word(cpu, inst)
    cpu.regs.a[inst.a] = add(cpu.regs.a[inst.a], cpu.regs.a[inst.a] & operand)


@page1(0o15, "LLP")
def load_logical_product(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[inst.a] = _word(cpu, inst) & cpu.regs.a[inst.a]


@page1(0o16, "NLP")
def subtract_logical_product(cpu: "CPU", inst: Instruction) -> None:
    product = _word(cpu, inst) & cpu.regs.a[inst.a]
    cpu.regs.a[_next(inst.a)] = sub(cpu.regs.a[_next(inst.a)], product)


@page1(0o17, "LLPN")
def load_logical_product_next(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[_next(inst.a)] = _word(cpu, inst) & cpu.regs.a[inst.a]


@page1(0o20, "CNT")
def count_ones(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.a[inst.a] = _word(cpu, inst).bit_count()


@page1(0o22, "XR")
def execute_remote(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.p = inst.y


@page1(0o23, "XRL")
def execute_remote_lower(cpu: "CPU", inst: Instruction) -> None:
    cpu.regs.p = lower(inst.y)


@page1(0o24, "SLP")
def store_logical_product(cpu: "CPU", inst: Instruction) -> None:
    value = cpu.regs.a[inst.a] & cpu.regs.a[_next(inst.a)]
    cpu.mem.write(effective_address(cpu, inst), value)


@page1(0o25, "SSUM")
def store_sum(cpu: "CPU", inst: Instruction) -> None:
    value = add(cpu.regs.a[inst.a], cpu.regs.a[_next(inst.a)])
    cpu.mem.write(effective_address(cpu, inst), value)


@page1(0o26, "SDIF")
def store_difference(cpu: "CPU", inst: Instruction) -> None:
    value = sub(cpu.regs.a[_next(inst.a)], cpu.regs.a[inst.a])
    cpu.mem.write(effective_address(cpu, inst), value)


@page1(0o27, "DS")
def double_store_a(cpu: "CPU", inst: Instruction) -> None:
    address = effective_address(cpu, inst)
    cpu.mem.write(address, cpu.regs.a[_next(inst.a)])
    cpu.mem.write(address + 1, cpu.regs.a[inst.a])


def _replace_word(cpu: "CPU", inst: Instruction, compute: Callable[[int, int], int]) -> None:
    address = effective_address(cpu, inst)
    value = compute(cpu.regs.a[inst.a], cpu.mem.read(address)) & MASK
    cpu.regs.a[inst.a] = value
    cpu.mem.write(address, value)


@page1(0o30, "ROR")
def replace_inclusive_or(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: a | m)


@page1(0o31, "RSC")
def replace_selective_clear(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: a & ~m)


@page1(0o32, "RMS")
def replace_selective_substitute(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: (m & ~a) | (a & m))


@page1(0o33, "RXOR")
def replace_exclusive_or(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: a ^ m)


@page1(0o34, "RALP")
def replace_add_logical_product(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: add(a, a & m))


@page1(0o35, "RLP")
def replace_logical_product(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: a & m)


@page1(0o36, "RNLP")
def replace_subtract_logical_product(cpu: "CPU", inst: Instruction) -> None:
    _replace_word(cpu, inst, lambda a, m: sub(a, a & m))
