"""Instruction formats and opcode dispatch table.

Placeholder. Field layouts and opcodes will come from the ISA reference.
Each handler takes (cpu, inst) and performs the instruction. Register a
handler with the @opcode decorator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Callable

from .word import bits

if TYPE_CHECKING:
    from .cpu import CPU


@dataclass(frozen=True)
class Instruction:
    raw: int
    f: int  # function code (opcode)
    # TODO: add the remaining fields (registers, index, y/displacement, etc.)


def decode(word: int) -> Instruction:
    # TODO: replace with the real field layout. For now the top 6 bits are the opcode.
    return Instruction(raw=word, f=bits(word, 31, 26))


Handler = Callable[["CPU", Instruction], None]
DISPATCH: dict[int, Handler] = {}


def opcode(code: int, mnemonic: str) -> Callable[[Handler], Handler]:
    def register(fn: Handler) -> Handler:
        if code in DISPATCH:
            raise ValueError(f"opcode {code:o} already registered")
        fn.mnemonic = mnemonic  # type: ignore[attr-defined]
        DISPATCH[code] = fn
        return fn

    return register
