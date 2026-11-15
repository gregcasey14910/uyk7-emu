"""Main memory: a flat array of 32-bit words."""

from .word import MASK


class MemoryError_(Exception):
    """Address out of range (named to avoid shadowing the builtin MemoryError)."""


class Memory:
    def __init__(self, size_words: int = 1 << 18):
        self.size = size_words
        self._cells = [0] * size_words
        self.last_address = 0     # the address most recently sent to memory
        self.accesses = 0         # count of reads + writes (lets the CPU see operand use)

    def _check(self, addr: int) -> None:
        if not 0 <= addr < self.size:
            raise MemoryError_(f"address {addr:o} (octal) out of range")

    def read(self, addr: int) -> int:
        self._check(addr)
        self.last_address = addr
        self.accesses += 1
        return self._cells[addr]

    def write(self, addr: int, value: int) -> None:
        self._check(addr)
        self.last_address = addr
        self.accesses += 1
        self._cells[addr] = value & MASK

    def load(self, words: list[int], origin: int = 0) -> None:
        for i, w in enumerate(words):
            self.write(origin + i, w)
