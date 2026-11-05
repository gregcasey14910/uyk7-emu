from uyk7.word import MASK, add, is_zero, negate, sub, to_int, to_word


def test_round_trip():
    for v in (0, 1, -1, 12345, -12345, (1 << 31) - 1, -((1 << 31) - 1)):
        assert to_int(to_word(v)) == v


def test_negative_zero():
    assert is_zero(0)
    assert is_zero(MASK)
    assert to_int(MASK) == 0


def test_end_around_carry():
    assert to_int(add(to_word(5), to_word(-3))) == 2
    assert to_int(sub(to_word(3), to_word(5))) == -2


def test_negate():
    assert negate(to_word(7)) == to_word(-7)
