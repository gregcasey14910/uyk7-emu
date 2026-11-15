"""Instruction handlers for every entry in repertoire.CATALOG.

Each handler follows the card description quoted in the catalog. Notation:
Aa / A(a+1) accumulators, (Aa+1, Aa) a 64-bit pair with Aa+1 most significant.
"""

from __future__ import annotations

from fractions import Fraction
from math import isqrt
from typing import TYPE_CHECKING

from .isa import (
    operand,
    ADDRESS_MASK,
    B_MASK,
    MASK64,
    FloatingPointError_,
    HalfInstruction,
    IllegalInstruction,
    Instruction,
    add64_od,
    add_od,
    constant_plus_b,
    decode,
    effective_address,
    execute_half,
    execute_word,
    from_int64,
    handler,
    index_value,
    is_half_opcode,
    lookup,
    read_operand,
    require_memory_k,
    sign_extend_16,
    store_operand,
    sub_od,
    to_int64,
    write_word,
)
from .repertoire import COMPARE_TYPE, REPEATABLE
from .word import MASK, SIGN, is_negative, is_zero, lower, negate, to_int, to_word

if TYPE_CHECKING:
    from .cpu import CPU


def _next(a: int) -> int:
    return (a + 1) & 7


def _word(cpu: "CPU", inst: Instruction) -> int:
    return operand(cpu, cpu.mem.read(effective_address(cpu, inst)))


def _magnitude(word: int) -> int:
    return negate(word) if is_negative(word) else word & MASK


def _increment_b(cpu: "CPU", b: int, amount: int = 1) -> None:
    """Bb + amount on the lower 16 bits; upper 3 bits kept."""
    value = cpu.regs.b[b]
    cpu.regs.b[b] = (value & ~0xFFFF & B_MASK) | ((value + amount) & 0xFFFF)


def _pair(cpu: "CPU", a: int) -> int:
    """Raw 64-bit pattern of (Aa+1, Aa), Aa+1 most significant."""
    return (cpu.regs.a[_next(a)] << 32) | cpu.regs.a[a]


def _set_pair(cpu: "CPU", a: int, value: int) -> None:
    cpu.regs.a[_next(a)] = (value >> 32) & MASK
    cpu.regs.a[a] = value & MASK


def _int_pair(cpu: "CPU", a: int) -> int:
    return to_int64(cpu.regs.a[_next(a)], cpu.regs.a[a])


def _set_int_pair(cpu: "CPU", a: int, value: int) -> None:
    high, low = from_int64(value)
    cpu.regs.a[_next(a)] = high
    cpu.regs.a[a] = low


# =========================================================================
# Format I: k-qualified operands


@handler("LA")
def _la(cpu, inst):
    cpu.regs.a[inst.a] = read_operand(cpu, inst)


@handler("LXB")
def _lxb(cpu, inst):
    cpu.regs.a[inst.a] = read_operand(cpu, inst)
    _increment_b(cpu, inst.b)


@handler("LDIF")
def _ldif(cpu, inst):
    cpu.regs.a[_next(inst.a)] = sub_od(cpu, read_operand(cpu, inst), cpu.regs.a[inst.a])


@handler("ANA")
def _ana(cpu, inst):
    cpu.regs.a[inst.a] = sub_od(cpu, cpu.regs.a[inst.a], read_operand(cpu, inst))


@handler("AA")
def _aa(cpu, inst):
    cpu.regs.a[inst.a] = add_od(cpu, cpu.regs.a[inst.a], read_operand(cpu, inst))


@handler("LSUM")
def _lsum(cpu, inst):
    cpu.regs.a[_next(inst.a)] = add_od(cpu, cpu.regs.a[inst.a], read_operand(cpu, inst))


@handler("LNA")
def _lna(cpu, inst):
    cpu.regs.a[inst.a] = negate(read_operand(cpu, inst))


@handler("LM")
def _lm(cpu, inst):
    cpu.regs.a[inst.a] = _magnitude(read_operand(cpu, inst))


@handler("LB")
def _lb(cpu, inst):
    cpu.regs.b[inst.a] = read_operand(cpu, inst) & B_MASK


def _b_arith(cpu, inst, subtract: bool) -> None:
    value = cpu.regs.b[inst.a]
    operand = read_operand(cpu, inst)
    result = sub_od(cpu, lower(value), operand) if subtract else add_od(cpu, lower(value), operand)
    cpu.regs.b[inst.a] = (value & ~0xFFFF & B_MASK) | lower(result)


@handler("AB")
def _ab(cpu, inst):
    _b_arith(cpu, inst, subtract=False)


@handler("ANB")
def _anb(cpu, inst):
    _b_arith(cpu, inst, subtract=True)


@handler("SB")
def _sb(cpu, inst):
    store_operand(cpu, inst, cpu.regs.b[inst.a] & B_MASK)


@handler("SA")
def _sa(cpu, inst):
    store_operand(cpu, inst, cpu.regs.a[inst.a])


@handler("SXB")
def _sxb(cpu, inst):
    store_operand(cpu, inst, cpu.regs.a[inst.a])
    _increment_b(cpu, inst.b)


@handler("SNA")
def _sna(cpu, inst):
    store_operand(cpu, inst, negate(cpu.regs.a[inst.a]))


@handler("SM")
def _sm(cpu, inst):
    store_operand(cpu, inst, _magnitude(cpu.regs.a[inst.a]))


def _bit_number(inst: Instruction) -> int:
    if inst.ak > 31:
        raise IllegalInstruction(f"bit number {inst.ak} (a*8+k) is outside 0-31")
    return inst.ak


@handler("BZ")
def _bz(cpu, inst):
    address = effective_address(cpu, inst)
    write_word(cpu, address, cpu.mem.read(address) & ~(1 << _bit_number(inst)))


@handler("BS")
def _bs(cpu, inst):
    address = effective_address(cpu, inst)
    write_word(cpu, address, cpu.mem.read(address) | (1 << _bit_number(inst)))


@handler("BC")
def _bc(cpu, inst):
    bit = (_word(cpu, inst) >> _bit_number(inst)) & 1
    cpu.set_equal_only(bit == 0)


def _replace(cpu, inst, compute, destination: int) -> None:
    require_memory_k(inst)
    result = compute(read_operand(cpu, inst)) & MASK
    store_operand(cpu, inst, result)
    cpu.regs.a[destination] = result


@handler("RA")
def _ra(cpu, inst):
    _replace(cpu, inst, lambda y: add_od(cpu, cpu.regs.a[inst.a], y), _next(inst.a))


@handler("RI")
def _ri(cpu, inst):
    _replace(cpu, inst, lambda y: add_od(cpu, y, 1), inst.a)


@handler("RAN")
def _ran(cpu, inst):
    _replace(cpu, inst, lambda y: sub_od(cpu, y, cpu.regs.a[inst.a]), _next(inst.a))


@handler("RD")
def _rd(cpu, inst):
    _replace(cpu, inst, lambda y: sub_od(cpu, y, 1), inst.a)


def _multiply(cpu, a: int, operand: int) -> None:
    _set_int_pair(cpu, a, to_int(cpu.regs.a[a]) * to_int(operand))


def _divide(cpu, a: int, operand: int) -> None:
    dividend = _int_pair(cpu, a)
    divisor = to_int(operand)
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
    cpu.regs.a[a] = to_word(quotient)
    cpu.regs.a[_next(a)] = to_word(remainder)


@handler("M")
def _m(cpu, inst):
    _multiply(cpu, inst.a, read_operand(cpu, inst))


@handler("D")
def _d(cpu, inst):
    _divide(cpu, inst.a, read_operand(cpu, inst))


@handler("CXI")
def _cxi(cpu, inst):
    operand = to_int(read_operand(cpu, inst))
    if lower(cpu.regs.b[inst.a]) >= operand:
        cpu.within_limits = False
        cpu.regs.b[inst.a] &= ~0xFFFF & B_MASK
    else:
        cpu.within_limits = True
        _increment_b(cpu, inst.a)


@handler("C")
def _c(cpu, inst):
    cpu.set_compare(cpu.regs.a[inst.a], read_operand(cpu, inst))


@handler("CL")
def _cl(cpu, inst):
    cpu.set_limits(to_int(cpu.regs.a[inst.a]), to_int(cpu.regs.a[_next(inst.a)]),
                   to_int(read_operand(cpu, inst)))


@handler("CM")
def _cm(cpu, inst):
    cpu.set_compare(cpu.regs.a[_next(inst.a)], cpu.regs.a[inst.a] & read_operand(cpu, inst))


@handler("CG")
def _cg(cpu, inst):
    difference = _magnitude(sub_od(cpu, read_operand(cpu, inst), cpu.regs.a[inst.a]))
    cpu.set_compare(difference, cpu.regs.a[_next(inst.a)])


@handler("LCT")
def _lct(cpu, inst):
    cpu.cmr_write(inst.ak, _word(cpu, inst))


@handler("LCI")
def _lci(cpu, inst):
    cpu.cmr_write(inst.ak + 0o100, _word(cpu, inst))


@handler("SCT")
def _sct(cpu, inst):
    write_word(cpu, effective_address(cpu, inst), cpu.cmr_read(inst.ak))


@handler("SCI")
def _sci(cpu, inst):
    write_word(cpu, effective_address(cpu, inst), cpu.cmr_read(inst.ak + 0o100))


# =========================================================================
# Format II (page 1): whole-word operands


@handler("OR")
def _or(cpu, inst):
    cpu.regs.a[inst.a] |= _word(cpu, inst)


@handler("SC")
def _sc(cpu, inst):
    cpu.regs.a[inst.a] &= ~_word(cpu, inst) & MASK


def _selective_substitute(cpu, inst) -> int:
    mask = cpu.regs.a[inst.a]
    nxt = _next(inst.a)
    cpu.regs.a[nxt] = (cpu.regs.a[nxt] & ~mask & MASK) | (_word(cpu, inst) & mask)
    return cpu.regs.a[nxt]


@handler("MS")
def _ms(cpu, inst):
    _selective_substitute(cpu, inst)


@handler("XOR")
def _xor(cpu, inst):
    cpu.regs.a[inst.a] ^= _word(cpu, inst)


@handler("ALP")
def _alp(cpu, inst):
    nxt = _next(inst.a)
    cpu.regs.a[nxt] = add_od(cpu, cpu.regs.a[nxt], _word(cpu, inst) & cpu.regs.a[inst.a])


@handler("LLP")
def _llp(cpu, inst):
    cpu.regs.a[inst.a] &= _word(cpu, inst)


@handler("NLP")
def _nlp(cpu, inst):
    nxt = _next(inst.a)
    cpu.regs.a[nxt] = sub_od(cpu, cpu.regs.a[nxt], _word(cpu, inst) & cpu.regs.a[inst.a])


@handler("LLPN")
def _llpn(cpu, inst):
    cpu.regs.a[_next(inst.a)] = _word(cpu, inst) & cpu.regs.a[inst.a]


@handler("CNT")
def _cnt(cpu, inst):
    cpu.regs.a[inst.a] = _word(cpu, inst).bit_count()


_remote_depth = 0


def _execute_remote(cpu, word: int, lower_half: bool) -> None:
    global _remote_depth
    if _remote_depth > 16:
        raise IllegalInstruction("execute-remote chain deeper than 16")
    _remote_depth += 1
    try:
        if lower_half:
            execute_half(cpu, word & 0xFFFF)
        elif is_half_opcode(word >> 26):
            execute_half(cpu, word >> 16)
        else:
            execute_word(cpu, word)
    finally:
        _remote_depth -= 1


@handler("XR")
def _xr(cpu, inst):
    _execute_remote(cpu, _word(cpu, inst), lower_half=False)


@handler("XRL")
def _xrl(cpu, inst):
    _execute_remote(cpu, _word(cpu, inst), lower_half=True)


@handler("SLP")
def _slp(cpu, inst):
    write_word(cpu, effective_address(cpu, inst), cpu.regs.a[_next(inst.a)] & cpu.regs.a[inst.a])


@handler("SSUM")
def _ssum(cpu, inst):
    nxt = _next(inst.a)
    cpu.regs.a[nxt] = add_od(cpu, cpu.regs.a[inst.a], cpu.regs.a[nxt])
    write_word(cpu, effective_address(cpu, inst), cpu.regs.a[nxt])


@handler("SDIF")
def _sdif(cpu, inst):
    nxt = _next(inst.a)
    cpu.regs.a[nxt] = sub_od(cpu, cpu.regs.a[nxt], cpu.regs.a[inst.a])
    write_word(cpu, effective_address(cpu, inst), cpu.regs.a[nxt])


@handler("DS")
def _ds(cpu, inst):
    address = effective_address(cpu, inst)
    write_word(cpu, address, cpu.regs.a[inst.a])
    write_word(cpu, (address + 1) & ADDRESS_MASK, cpu.regs.a[_next(inst.a)])


def _replace_a(cpu, inst, compute) -> None:
    address = effective_address(cpu, inst)
    value = compute(cpu.regs.a[inst.a], operand(cpu, cpu.mem.read(address))) & MASK
    cpu.regs.a[inst.a] = value
    write_word(cpu, address, value)


def _replace_next(cpu, inst, compute) -> None:
    address = effective_address(cpu, inst)
    value = compute(operand(cpu, cpu.mem.read(address))) & MASK
    cpu.regs.a[_next(inst.a)] = value
    write_word(cpu, address, value)


@handler("ROR")
def _ror(cpu, inst):
    _replace_a(cpu, inst, lambda a, y: a | y)


@handler("RSC")
def _rsc(cpu, inst):
    _replace_a(cpu, inst, lambda a, y: a & ~y)


@handler("RMS")
def _rms(cpu, inst):
    write_word(cpu, effective_address(cpu, inst), _selective_substitute(cpu, inst))


@handler("RXOR")
def _rxor(cpu, inst):
    _replace_a(cpu, inst, lambda a, y: a ^ y)


@handler("RALP")
def _ralp(cpu, inst):
    _replace_next(cpu, inst,
                  lambda y: add_od(cpu, cpu.regs.a[_next(inst.a)], y & cpu.regs.a[inst.a]))


@handler("RLP")
def _rlp(cpu, inst):
    _replace_next(cpu, inst, lambda y: y & cpu.regs.a[inst.a])


@handler("RNLP")
def _rnlp(cpu, inst):
    _replace_next(cpu, inst,
                  lambda y: sub_od(cpu, cpu.regs.a[_next(inst.a)], y & cpu.regs.a[inst.a]))


@handler("TSF")
def _tsf(cpu, inst):
    address = effective_address(cpu, inst)
    word = operand(cpu, cpu.mem.read(address))
    cpu.set_equal_only(not word & SIGN)
    write_word(cpu, address, word | SIGN)


# ------------------------------------------------------------ double precision


def _y_pair(cpu, inst) -> tuple[int, int]:
    """(raw 64-bit pattern of (Y+1, Y), address of Y)."""
    address = effective_address(cpu, inst)
    low = cpu.mem.read(address)
    high = cpu.mem.read((address + 1) & ADDRESS_MASK)
    operand(cpu, low, high)
    return (high << 32) | low, address


@handler("DL")
def _dl(cpu, inst):
    _set_pair(cpu, inst.a, _y_pair(cpu, inst)[0])


@handler("DA")
def _da(cpu, inst):
    _set_pair(cpu, inst.a, add64_od(cpu, _pair(cpu, inst.a), _y_pair(cpu, inst)[0]))


@handler("DAN")
def _dan(cpu, inst):
    operand = (~_y_pair(cpu, inst)[0]) & MASK64
    _set_pair(cpu, inst.a, add64_od(cpu, _pair(cpu, inst.a), operand))


@handler("DC")
def _dc(cpu, inst):
    y = _y_pair(cpu, inst)[0]
    cpu.compare(_int_pair(cpu, inst.a), to_int64(y >> 32, y & MASK))


@handler("LBMP")
def _lbmp(cpu, inst):
    """Simplified: (Y) 17-0 -> Sa only (no SPR/SIR, no privilege rule yet)."""
    cpu.regs.s[inst.a] = _word(cpu, inst) & ADDRESS_MASK


# ------------------------------------------------------------ floating point
#
# Characteristic word: ones' complement integer (sign filled from bit 15).
# Mantissa word: ones' complement fraction, value = m / 2**31.
# Number = mantissa * 2**characteristic; normalized when bit 30 != bit 31.

_CHAR_LIMIT = (1 << 15) - 1


def _fp_unpack(cpu, char_word: int, mant_word: int) -> tuple[int, int]:
    return to_int(char_word), to_int(mant_word)


def _fp_pack(cpu, a: int, mantissa: Fraction, exponent: int, rounded: bool) -> None:
    """Normalize mantissa*2**(exponent-31) into Aa (characteristic), Aa+1 (mantissa)."""
    if mantissa == 0:
        cpu.regs.a[a] = 0
        cpu.regs.a[_next(a)] = 0
        return
    sign = -1 if mantissa < 0 else 1
    magnitude = abs(mantissa)
    # scale so 2**30 <= magnitude < 2**31
    shift = 30 - (magnitude.numerator.bit_length() - magnitude.denominator.bit_length())
    magnitude *= Fraction(2) ** shift
    exponent -= shift
    while magnitude >= 1 << 31:
        magnitude /= 2
        exponent += 1
    while magnitude < 1 << 30:
        magnitude *= 2
        exponent -= 1
    value = int(magnitude + Fraction(1, 2)) if rounded else int(magnitude)
    if value >= 1 << 31:
        value >>= 1
        exponent += 1
    if abs(exponent) > _CHAR_LIMIT:
        raise FloatingPointError_("floating point characteristic overflow/underflow")
    cpu.regs.a[a] = to_word(exponent)
    cpu.regs.a[_next(a)] = to_word(sign * value)


def _fp_operands(cpu, inst):
    address = effective_address(cpu, inst)
    ea, ma = _fp_unpack(cpu, cpu.regs.a[inst.a], cpu.regs.a[_next(inst.a)])
    first = operand(cpu, cpu.mem.read(address), cpu.mem.read((address + 1) & ADDRESS_MASK))
    ey, my = _fp_unpack(cpu, first, cpu.q)
    return ea, ma, ey, my


def _truncate_shift(m: int, n: int) -> int:
    """Right shift a signed mantissa toward zero (ones' complement sign-fill shift)."""
    if n >= 64:
        return 0
    return -((-m) >> n) if m < 0 else m >> n


def _fp_add(cpu, inst, subtract: bool, rounded: bool) -> None:
    ea, ma, ey, my = _fp_operands(cpu, inst)
    if subtract:
        my = -my
    if ma == 0:
        ea = ey
    elif my == 0:
        ey = ea
    if ea >= ey:
        my, exponent = _truncate_shift(my, ea - ey), ea
    else:
        ma, exponent = _truncate_shift(ma, ey - ea), ey
    _fp_pack(cpu, inst.a, Fraction(ma + my), exponent, rounded)


def _fp_multiply(cpu, inst, rounded: bool) -> None:
    ea, ma, ey, my = _fp_operands(cpu, inst)
    _fp_pack(cpu, inst.a, Fraction(ma * my, 1 << 31), ea + ey, rounded)


def _fp_divide(cpu, inst, rounded: bool) -> None:
    ea, ma, ey, my = _fp_operands(cpu, inst)
    if my == 0:
        raise FloatingPointError_("floating point divide by zero")
    _fp_pack(cpu, inst.a, Fraction(ma, my) * (1 << 31), ea - ey, rounded)


@handler("FA")
def _fa(cpu, inst):
    _fp_add(cpu, inst, subtract=False, rounded=False)


@handler("FAN")
def _fan(cpu, inst):
    _fp_add(cpu, inst, subtract=True, rounded=False)


@handler("FM")
def _fm(cpu, inst):
    _fp_multiply(cpu, inst, rounded=False)


@handler("FD")
def _fd(cpu, inst):
    _fp_divide(cpu, inst, rounded=False)


@handler("FAR")
def _far(cpu, inst):
    _fp_add(cpu, inst, subtract=False, rounded=True)


@handler("FANR")
def _fanr(cpu, inst):
    _fp_add(cpu, inst, subtract=True, rounded=True)


@handler("FMR")
def _fmr(cpu, inst):
    _fp_multiply(cpu, inst, rounded=True)


@handler("FDR")
def _fdr(cpu, inst):
    _fp_divide(cpu, inst, rounded=True)


# ------------------------------------------------------------ executive / I-O


def _ioc(cpu, a: int):
    if a > 3:
        raise IllegalInstruction(f"IOC {a} does not exist (0-3)")
    return cpu.ioc[a]


@handler("XS")
def _xs(cpu, inst):
    cpu.enter_interrupt(4, constant_plus_b(cpu, inst))


@handler("IPI")
def _ipi(cpu, inst):
    cpu.ipi_sent = constant_plus_b(cpu, inst)


@handler("AEI")
def _aei(cpu, inst):
    _ioc(cpu, inst.a).monitor_enable |= constant_plus_b(cpu, inst)


@handler("PEI")
def _pei(cpu, inst):
    _ioc(cpu, inst.a).monitor_enable &= ~constant_plus_b(cpu, inst) & 0xFFFF


@handler("LIM")
def _lim(cpu, inst):
    _ioc(cpu, inst.a).monitor_clock = constant_plus_b(cpu, inst)


@handler("IO")
def _io(cpu, inst):
    _ioc(cpu, inst.a).initiated.append(effective_address(cpu, inst))


@handler("IR")
def _ir(cpu, inst):
    cpu.interrupt_return()


def _repeat_done(cpu, condition: int, compare_type: bool, a: int) -> bool:
    if compare_type:
        eq, ge, outside = cpu.equal, cpu.greater_or_equal, not cpu.within_limits
        return (not eq, eq, ge and not eq, ge, not ge, (not ge) or eq, outside,
                not outside)[condition]
    value = cpu.regs.a[a]
    if condition == 0:
        return not is_zero(value)
    if condition == 1:
        return is_zero(value)
    if condition == 2:
        return not is_negative(value)
    if condition == 3:
        return is_negative(value)
    if condition in (5, 6):
        stored = cpu.last_store
        if stored is None:
            return False
        even = stored.bit_count() % 2 == 0
        return even if condition == 5 else not even
    return False  # 4 and 7: do not terminate


@handler("RP")
def _rp(cpu, inst):
    ni_address = cpu.regs.p
    word = cpu.mem.read(ni_address)
    if is_half_opcode(word >> 26):
        raise IllegalInstruction("RP: next instruction must be a full-word instruction")
    ni = decode(word)
    entry = lookup(ni)
    if entry is None or entry.mnemonic not in REPEATABLE:
        name = entry.mnemonic if entry else f"opcode {ni.f:o}"
        raise IllegalInstruction(f"RP: {name} is not repeatable")
    increment = sign_extend_16(inst.sy) & 0xFFFF
    compare_type = entry.mnemonic in COMPARE_TYPE
    cpu.r = lower(cpu.regs.b[7])                   # R: the repeat counter, from B7
    while lower(cpu.regs.b[7]) != 0:
        cpu.last_store = None
        execute_word(cpu, word)
        cpu.cycles += 1
        _increment_b(cpu, 7, -1)
        cpu.r = lower(cpu.regs.b[7])
        if ni.b:
            _increment_b(cpu, ni.b, increment)
        if _repeat_done(cpu, inst.a, compare_type, ni.a):
            break
    cpu.jump(ni_address + 1)


# =========================================================================
# Format III: jumps


def _jump_if(cpu, inst, condition: bool) -> None:
    if condition:
        cpu.jump(effective_address(cpu, inst))


@handler("JEP")
def _jep(cpu, inst):
    _jump_if(cpu, inst, (cpu.regs.a[_next(inst.a)] & cpu.regs.a[inst.a]).bit_count() % 2 == 0)


@handler("JOP")
def _jop(cpu, inst):
    _jump_if(cpu, inst, (cpu.regs.a[_next(inst.a)] & cpu.regs.a[inst.a]).bit_count() % 2 == 1)


@handler("DJZ")
def _djz(cpu, inst):
    _jump_if(cpu, inst, _int_pair(cpu, inst.a) == 0)


@handler("DJNZ")
def _djnz(cpu, inst):
    _jump_if(cpu, inst, _int_pair(cpu, inst.a) != 0)


@handler("JP")
def _jp(cpu, inst):
    _jump_if(cpu, inst, not is_negative(cpu.regs.a[inst.a]))


@handler("JN")
def _jn(cpu, inst):
    _jump_if(cpu, inst, is_negative(cpu.regs.a[inst.a]))


@handler("JZ")
def _jz(cpu, inst):
    _jump_if(cpu, inst, is_zero(cpu.regs.a[inst.a]))


@handler("JNZ")
def _jnz(cpu, inst):
    _jump_if(cpu, inst, not is_zero(cpu.regs.a[inst.a]))


@handler("LBJ")
def _lbj(cpu, inst):
    target = effective_address(cpu, inst)
    cpu.regs.b[inst.a] = cpu.regs.p & B_MASK
    cpu.jump(target)


@handler("JBNZ")
def _jbnz(cpu, inst):
    if lower(cpu.regs.b[inst.a]) != 0:
        target = effective_address(cpu, inst)
        _increment_b(cpu, inst.a, -1)
        cpu.jump(target)


@handler("JS")
def _js(cpu, inst):
    cpu.jump(lower(inst.sy + index_value(cpu, inst.b)))


@handler("JL")
def _jl(cpu, inst):
    cpu.jump(effective_address(cpu, inst), lower=True)


@handler("JNF")
def _jnf(cpu, inst):
    take = not cpu.overflow
    cpu.overflow = False
    _jump_if(cpu, inst, take)


@handler("JOF")
def _jof(cpu, inst):
    take = cpu.overflow
    cpu.overflow = False
    _jump_if(cpu, inst, take)


@handler("JNE", "JE", "JG", "JGE", "JLT", "JLE", "JNW", "JW")
def _jcd(cpu, inst):
    eq, ge, within = cpu.equal, cpu.greater_or_equal, cpu.within_limits
    take = (not eq, eq, ge and not eq, ge, not ge, (not ge) or eq, not within, within)[inst.a]
    _jump_if(cpu, inst, take)


def _return_jump(cpu, inst) -> None:
    target = effective_address(cpu, inst)
    write_word(cpu, target, cpu.regs.p)
    cpu.jump(target + 1)


@handler("RJ")
def _rj(cpu, inst):
    _return_jump(cpu, inst)


@handler("RJC")
def _rjc(cpu, inst):
    if inst.a in cpu.switches:
        _return_jump(cpu, inst)


@handler("RJSC")
def _rjsc(cpu, inst):
    if inst.a in cpu.switches:
        _return_jump(cpu, inst)
        cpu.stop("STOP SWITCH", inst.a)


@handler("J")
def _j(cpu, inst):
    cpu.jump(effective_address(cpu, inst))


@handler("JC")
def _jc(cpu, inst):
    _jump_if(cpu, inst, inst.a in cpu.switches)


@handler("JSC")
def _jsc(cpu, inst):
    if inst.a in cpu.switches:
        cpu.jump(effective_address(cpu, inst))
        cpu.stop("STOP SWITCH", inst.a)


# =========================================================================
# Format IV: halfword instructions


@handler("HSCT")
def _hsct(cpu, h: HalfInstruction):
    cpu.regs.a[h.b] = cpu.cmr_read(h.af4)


@handler("HSCI")
def _hsci(cpu, h):
    cpu.regs.a[h.b] = cpu.cmr_read(h.af4 + 0o100)


@handler("HLCT")
def _hlct(cpu, h):
    cpu.cmr_write(h.af4, cpu.regs.a[h.b])


@handler("HLCI")
def _hlci(cpu, h):
    cpu.cmr_write(h.af4 + 0o100, cpu.regs.a[h.b])


def _shift_count(cpu, h: HalfInstruction) -> int:
    if not h.m & 0b1000000:
        return h.m & 0o77
    b = (h.m >> 1) & 7
    source = cpu.regs.a[b] if h.m & 0b100000 else cpu.regs.b[b]
    return source & 0o77


@handler("HLC")
def _hlc(cpu, h):
    n = _shift_count(cpu, h) % 32
    v = cpu.regs.a[h.a]
    cpu.regs.a[h.a] = ((v << n) | (v >> (32 - n))) & MASK if n else v


@handler("HDLC")
def _hdlc(cpu, h):
    n = _shift_count(cpu, h) % 64
    v = _pair(cpu, h.a)
    _set_pair(cpu, h.a, ((v << n) | (v >> (64 - n))) & MASK64 if n else v)


@handler("HRZ")
def _hrz(cpu, h):
    n = _shift_count(cpu, h)
    cpu.regs.a[h.a] = cpu.regs.a[h.a] >> n if n < 32 else 0


@handler("HDRZ")
def _hdrz(cpu, h):
    n = _shift_count(cpu, h)
    _set_pair(cpu, h.a, _pair(cpu, h.a) >> n if n < 64 else 0)


def _sign_fill_shift(value: int, n: int, bits: int) -> int:
    full = (1 << bits) - 1
    if not value >> (bits - 1):
        return value >> n if n < bits else 0
    if n >= bits:
        return full
    return ((value >> n) | (full << (bits - n))) & full


@handler("HRS")
def _hrs(cpu, h):
    cpu.regs.a[h.a] = _sign_fill_shift(cpu.regs.a[h.a], _shift_count(cpu, h), 32)


@handler("HDRS")
def _hdrs(cpu, h):
    _set_pair(cpu, h.a, _sign_fill_shift(_pair(cpu, h.a), _shift_count(cpu, h), 64))


def _normalize(value: int, bits: int) -> tuple[int, int]:
    full = (1 << bits) - 1
    if value in (0, full):
        return value, 0
    count = 0
    while ((value >> (bits - 2)) & 1) == (value >> (bits - 1)):
        value = ((value << 1) | (value >> (bits - 1))) & full
        count += 1
    return value, count


@handler("HSF")
def _hsf(cpu, h):
    cpu.regs.a[h.a], count = _normalize(cpu.regs.a[h.a], 32)
    cpu.regs.a[h.b] = count


@handler("HDSF")
def _hdsf(cpu, h):
    value, count = _normalize(_pair(cpu, h.a), 64)
    _set_pair(cpu, h.a, value)
    cpu.regs.a[h.b] = count


@handler("HCP")
def _hcp(cpu, h):
    cpu.regs.a[h.a] = negate(cpu.regs.a[h.a])


@handler("HDCP")
def _hdcp(cpu, h):
    cpu.regs.a[h.a] = negate(cpu.regs.a[h.a])
    cpu.regs.a[_next(h.a)] = negate(cpu.regs.a[_next(h.a)])


@handler("HOR")
def _hor(cpu, h):
    cpu.regs.a[h.a] |= cpu.regs.a[h.b]


@handler("HA")
def _ha(cpu, h):
    cpu.regs.a[h.a] = add_od(cpu, cpu.regs.a[h.a], cpu.regs.a[h.b])


@handler("HAN")
def _han(cpu, h):
    cpu.regs.a[h.a] = sub_od(cpu, cpu.regs.a[h.a], cpu.regs.a[h.b])


@handler("HXOR")
def _hxor(cpu, h):
    cpu.regs.a[h.a] ^= cpu.regs.a[h.b]


@handler("HAND")
def _hand(cpu, h):
    cpu.regs.a[h.a] &= cpu.regs.a[h.b]


@handler("HM")
def _hm(cpu, h):
    _multiply(cpu, h.a, cpu.regs.a[h.b])


@handler("HD")
def _hd(cpu, h):
    _divide(cpu, h.a, cpu.regs.a[h.b])


@handler("HRT")
def _hrt(cpu, h):
    value = _int_pair(cpu, h.a)
    if value < 0:
        cpu.overflow = True
        return
    root = isqrt(value)
    cpu.regs.a[h.b] = to_word(root)
    cpu.regs.a[_next(h.b)] = to_word(value - root * root)


@handler("HLB")
def _hlb(cpu, h):
    cpu.regs.b[h.a] = cpu.regs.b[h.b]


@handler("HC")
def _hc(cpu, h):
    cpu.set_compare(cpu.regs.a[h.a], cpu.regs.a[h.b])


@handler("HCL")
def _hcl(cpu, h):
    cpu.set_limits(to_int(cpu.regs.a[h.a]), to_int(cpu.regs.a[_next(h.a)]),
                   to_int(cpu.regs.a[h.b]))


@handler("HCM")
def _hcm(cpu, h):
    cpu.set_compare(cpu.regs.a[_next(h.a)] & cpu.regs.a[h.a], cpu.regs.a[h.b])


@handler("HCB")
def _hcb(cpu, h):
    cpu.compare(cpu.regs.b[h.b] & B_MASK, cpu.regs.b[h.a] & B_MASK)


@handler("HSIM")
def _hsim(cpu, h):
    cpu.regs.a[h.b] = _ioc(cpu, h.a).monitor_clock


@handler("HSTC")
def _hstc(cpu, h):
    _ioc(cpu, h.a)
    cpu.regs.a[h.b] = cpu.real_time_clock & MASK


@handler("HPI")
def _hpi(cpu, h):
    from .cpu import ASR_CLASS_III_LOCKOUT

    cpu.asr |= ASR_CLASS_III_LOCKOUT


@handler("HAI")
def _hai(cpu, h):
    from .cpu import ASR_CLASS_III_LOCKOUT

    cpu.asr &= ~ASR_CLASS_III_LOCKOUT


@handler("HALT")
def _halt(cpu, h):
    cpu.stop("HALT", 4)  # the card calls HALT the "4-Stop"


@handler("HWFI")
def _hwfi(cpu, h):
    cpu.stop("WAIT")
