"""32-bit word helpers.

The UYK-7 uses 32-bit words and ones' complement arithmetic. Words are stored
as unsigned Python ints in the range 0..MASK. Adjust these helpers if the ISA
reference says otherwise.
"""

WORD_BITS = 32
MASK = (1 << WORD_BITS) - 1
SIGN = 1 << (WORD_BITS - 1)
HALF_MASK = (1 << (WORD_BITS // 2)) - 1


def to_word(value: int) -> int:
    """Encode a signed Python int as a ones' complement word."""
    if value < 0:
        return (~(-value)) & MASK
    return value & MASK


def to_int(word: int) -> int:
    """Decode a ones' complement word to a signed Python int (-0 becomes 0)."""
    word &= MASK
    if word & SIGN:
        return -((~word) & MASK)
    return word


def is_negative(word: int) -> bool:
    return bool(word & SIGN)


def is_zero(word: int) -> bool:
    """True for both +0 and -0."""
    word &= MASK
    return word == 0 or word == MASK


def subtract_bits(a: int, b: int, bits: int) -> int:
    """Ones' complement subtractive adder: a - b with end-around borrow.

    A subtractive adder never produces -0 except for (-0) - (+0); in
    particular x - x = +0 and x + (-x) = +0. This is assumed to match the
    AN/UYK-7 arithmetic section (UNIVAC practice).
    """
    mask = (1 << bits) - 1
    result = (a & mask) - (b & mask)
    if result < 0:
        result = (result - 1) & mask
    return result


def add(a: int, b: int) -> int:
    """Ones' complement add, done as a - (-b) on a subtractive adder."""
    return subtract_bits(a, ~b, WORD_BITS)


def negate(word: int) -> int:
    return (~word) & MASK


def sub(a: int, b: int) -> int:
    return subtract_bits(a, b, WORD_BITS)


def upper(word: int) -> int:
    return (word >> (WORD_BITS // 2)) & HALF_MASK


def lower(word: int) -> int:
    return word & HALF_MASK


def bits(word: int, hi: int, lo: int) -> int:
    """Extract bit field [hi..lo], with bit 31 as the most significant bit."""
    width = hi - lo + 1
    return (word >> lo) & ((1 << width) - 1)
