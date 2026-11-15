"""A small BASIC compiler that generates AN/UYK-7 machine code.

The program always starts at address 0. Layout: program code, the run-time
library routines it needs, then the data area (constants, string literals,
variables, temporaries, FOR limits, run-time cells, GOSUB stack, output buffer).

Language
    [line] statement [: statement ...]
    LET v = expr        (LET optional)   v: numeric variable, ARegX, or string A$ / $A
    PRINT item [; item | , item ...] [; | ,]
                        ; joins items, , inserts a tab; a newline ends the PRINT
                        unless it finishes with ; or ,
    IF expr relop expr THEN line | statement    relop: = <> < <= > >=
                        (both sides numeric, or both sides strings)
    IF [NOT] JUMPn THEN line | statement
                        console JUMP switch n (1-3) set (NOT: not set); compiles
                        to JC n, the Manual Jump (switch) instruction
    GOTO line   GOSUB line   RETURN
    FOR v = expr TO expr [STEP constant]  ...  NEXT [v]
    END   STOP          compile to HALT
    STOP n              conditional stop: halts only if console STOP switch n (5-7)
                        is set, and the next start continues with the next
                        statement; compiles to JSC n, the Manual Jump (stop switch)
    REM ...             comment
Numeric expressions: integers, variables, ARegX, + - * / (truncating), unary -,
    ( ), LEN(s$), ASC(s$), VAL(s$)
String expressions: "literal" ("" inside gives a quote), A$ or $A, s$ + s$,
    LEFT$(s$,n) RIGHT$(s$,n) MID$(s$,start[,n]) CHR$(n) STR$(n)

Strings: up to 32 8-bit ASCII characters, stored as a length word followed by
8 words holding 4 characters each (first character in bits 31-24). Character
access uses the k designator (k = 7, 6, 5, 4 select the four bytes).

Register use
    ARegX is the real accumulator AX. The compiler needs a working pair
    (W, W+1); it takes the highest pair the program does not name with ARegX.
    B1, B2, B6 = run-time scratch, B3 = output character count,
    B4 = RETURN target, B5 = GOSUB stack pointer, B7 = run-time call link.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .isa import (
    HNO,
    disassemble,
    encode_format_i as f1,
    encode_format_ii as f2,
    encode_format_iii as f3,
    encode_format_iv_a as h4,
    encode_format_iv_b as hb,
    pack_halves,
)
from .word import to_int, to_word

MAX_ADDRESS = 1 << 13          # y field reach without a base register
STACK_WORDS = 16
STRING_MAX = 32                # characters per string
STRING_WORDS = 1 + STRING_MAX // 4
OUTPUT_CHARS = 1024

# opcodes
LA, LB, AB, ANB, SB, SA, SXB = 0o10, 0o20, 0o21, 0o22, 0o23, 0o24, 0o25
AA, ANA, M, D, C = 0o14, 0o13, 0o40, 0o41, 0o44
HALT_HALF = h4(0o77, f4=6)
JUMP_ON = {"=": 1, "<>": 0, ">": 2, ">=": 3, "<": 4, "<=": 5}      # f=53 f3=1, a = condition
INVERSE = {"=": "<>", "<>": "=", ">": "<=", ">=": "<", "<": ">=", "<=": ">"}
JP, JN, JZ, JNZ = 0, 1, 2, 3                                       # f=51 f3

STRING_KINDS = {"str", "svar", "cat", "chr", "strfn", "left", "right", "mid"}
FUNCTIONS = {"LEN", "ASC", "VAL", "CHR$", "STR$", "LEFT$", "RIGHT$", "MID$"}
ROUTINE_NEEDS = {
    "PRINTNUM": ("NUM2STR", "PRINTSTR"),
    "PRINTSTR": ("GETC", "PUTOUT"),
    "PUTOUT": ("PUTC",),
    "COPY": ("GETC", "PUTC"),
    "CMP": ("GETC",),
    "NUM2STR": ("PUTC",),
    "STR2NUM": ("GETC",),
    "GETC": (),
    "PUTC": (),
}


class BasicError(Exception):
    def __init__(self, line: str, message: str):
        super().__init__(f"{line}: {message}" if line else message)
        self.line = line
        self.message = message


def is_string(node) -> bool:
    return node[0] in STRING_KINDS


def pack_string(text: str) -> list[int]:
    """Length word + 4 characters per word, first character in bits 31-24."""
    words = [len(text)]
    for i in range(0, len(text), 4):
        chunk = text[i:i + 4].ljust(4, "\0")
        word = 0
        for ch in chunk:
            word = (word << 8) | (ord(ch) & 0xFF)
        words.append(word)
    return words


def read_string(read: Callable[[int], int], address: int, limit: int = STRING_MAX) -> str:
    """Decode a packed string at address (length word first)."""
    length = max(0, min(read(address), limit))
    chars = []
    for i in range(length):
        word = read(address + 1 + i // 4)
        chars.append(chr((word >> (24 - 8 * (i % 4))) & 0xFF))
    return "".join(chars)


# ---------------------------------------------------------------------------
# Tokens

TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<str>"(?:[^"]|"")*")
  | (?P<num>\d+)
  | (?P<areg>AREG\d+)
  | (?P<pvar>\$[A-Z][A-Z0-9]*)
  | (?P<svar>[A-Z][A-Z0-9]*\$)
  | (?P<name>[A-Z][A-Z0-9]*)
  | (?P<op><>|<=|>=|[-+*/()=<>,:;])
""", re.VERBOSE | re.IGNORECASE)

KEYWORDS = {"LET", "PRINT", "IF", "THEN", "GOTO", "GOSUB", "RETURN", "FOR", "TO", "STEP",
            "NEXT", "END", "STOP", "REM", "INPUT"}


@dataclass
class Token:
    kind: str   # num, str, areg, name, svar, fn, kw, op, eol
    text: str
    value: int = 0


def tokenize(text: str, where: str) -> list[Token]:
    tokens: list[Token] = []
    pos = 0
    while pos < len(text):
        match = TOKEN_RE.match(text, pos)
        if not match:
            raise BasicError(where, f"unexpected character {text[pos]!r}")
        pos = match.end()
        kind = match.lastgroup
        raw = match.group()
        word = raw.upper()
        if kind == "ws":
            continue
        if kind == "str":
            literal = raw[1:-1].replace('""', '"')
            if len(literal) > STRING_MAX:
                raise BasicError(where, f"string literal longer than {STRING_MAX} characters")
            if any(not 0 < ord(ch) < 256 for ch in literal):
                raise BasicError(where, "string literal has a character outside 8-bit ASCII")
            tokens.append(Token("str", literal))
        elif kind == "num":
            tokens.append(Token("num", word, int(word)))
        elif kind == "areg":
            number = int(word[4:])
            if number > 7:
                raise BasicError(where, f"{raw}: only ARegX with X = 0-7 exists")
            tokens.append(Token("areg", word, number))
        elif kind == "pvar":
            tokens.append(Token("svar", word[1:] + "$"))   # $A is the same variable as A$
        elif kind == "svar":
            tokens.append(Token("fn" if word in FUNCTIONS else "svar", word))
        elif kind == "name":
            if word == "REM":
                break
            if word in FUNCTIONS:
                tokens.append(Token("fn", word))
            else:
                tokens.append(Token("kw" if word in KEYWORDS else "name", word))
        else:
            tokens.append(Token("op", word))
    tokens.append(Token("eol", ""))
    return tokens


# ---------------------------------------------------------------------------
# Parser. Numeric nodes: ("num", v) ("var", n) ("areg", x) ("neg", e)
# ("bin", op, l, r) ("len", s) ("asc", s) ("val", s).
# String nodes: ("str", text) ("svar", n) ("cat", a, b) ("chr", e) ("strfn", e)
# ("left", s, n) ("right", s, n) ("mid", s, start, n | None).


class Parser:
    def __init__(self, tokens: list[Token], where: str):
        self.tokens = tokens
        self.i = 0
        self.where = where

    @property
    def tok(self) -> Token:
        return self.tokens[self.i]

    def take(self) -> Token:
        token = self.tokens[self.i]
        self.i += 1
        return token

    def accept(self, text: str) -> bool:
        if self.tok.kind in ("op", "kw") and self.tok.text == text:
            self.i += 1
            return True
        return False

    def expect(self, text: str) -> None:
        if not self.accept(text):
            raise BasicError(self.where, f"expected {text!r}, found {self.tok.text or 'end of line'!r}")

    def numeric(self, node, what: str):
        if is_string(node):
            raise BasicError(self.where, f"type mismatch: {what} needs a number, not a string")
        return node

    def stringy(self, node, what: str):
        if not is_string(node):
            raise BasicError(self.where, f"type mismatch: {what} needs a string")
        return node

    def expression(self):
        node = self.term()
        while self.tok.kind == "op" and self.tok.text in "+-":
            op = self.take().text
            right = self.term()
            if is_string(node) or is_string(right):
                if op == "+" and is_string(node) and is_string(right):
                    node = ("cat", node, right)
                    continue
                raise BasicError(self.where, f"type mismatch: cannot use {op!r} with a string "
                                             "and a number" if op == "+" else
                                 "type mismatch: '-' does not work on strings")
            node = fold(("bin", op, node, right), self.where)
        return node

    def term(self):
        node = self.unary()
        while self.tok.kind == "op" and self.tok.text in "*/":
            op = self.take().text
            right = self.unary()
            self.numeric(node, f"'{op}'")
            self.numeric(right, f"'{op}'")
            node = fold(("bin", op, node, right), self.where)
        return node

    def unary(self):
        if self.accept("-"):
            inner = self.numeric(self.unary(), "unary '-'")
            return ("num", -inner[1]) if inner[0] == "num" else ("neg", inner)
        if self.accept("+"):
            return self.unary()
        return self.primary()

    def arguments(self, name: str, count: int, optional: int = 0) -> list:
        self.expect("(")
        args = [self.expression()]
        while self.accept(","):
            args.append(self.expression())
        self.expect(")")
        if not count <= len(args) <= count + optional:
            want = f"{count}" if not optional else f"{count} or {count + optional}"
            raise BasicError(self.where, f"{name} takes {want} argument(s)")
        return args

    def function(self, name: str):
        if name in ("LEN", "ASC", "VAL"):
            (s,) = self.arguments(name, 1)
            return (name.lower(), self.stringy(s, name))
        if name in ("CHR$", "STR$"):
            (n,) = self.arguments(name, 1)
            return ("chr" if name == "CHR$" else "strfn", self.numeric(n, name))
        if name in ("LEFT$", "RIGHT$"):
            s, n = self.arguments(name, 2)
            return (name[:-1].lower(), self.stringy(s, name), self.numeric(n, name))
        s, *rest = self.arguments(name, 2, optional=1)   # MID$
        start = self.numeric(rest[0], name)
        length = self.numeric(rest[1], name) if len(rest) > 1 else None
        return ("mid", self.stringy(s, name), start, length)

    def primary(self):
        token = self.take()
        if token.kind == "num":
            return ("num", token.value)
        if token.kind == "str":
            return ("str", token.text)
        if token.kind == "name":
            return ("var", token.text)
        if token.kind == "svar":
            return ("svar", token.text)
        if token.kind == "areg":
            return ("areg", token.value)
        if token.kind == "fn":
            return self.function(token.text)
        if token.kind == "op" and token.text == "(":
            node = self.expression()
            self.expect(")")
            return node
        raise BasicError(self.where, f"expected a value, found {token.text or 'end of line'!r}")

    def target(self):
        token = self.take()
        if token.kind == "name":
            return ("var", token.text)
        if token.kind == "svar":
            return ("svar", token.text)
        if token.kind == "areg":
            return ("areg", token.value)
        raise BasicError(self.where, f"cannot assign to {token.text!r}")

    def line_number(self) -> int:
        token = self.take()
        if token.kind != "num":
            raise BasicError(self.where, "expected a line number")
        return token.value


def fold(node, where: str = ""):
    _, op, left, right = node
    if left[0] == "num" and right[0] == "num":
        a, b = left[1], right[1]
        if op == "+":
            return ("num", a + b)
        if op == "-":
            return ("num", a - b)
        if op == "*":
            return ("num", a * b)
        if b == 0:
            raise BasicError(where, "division by zero")
        q = abs(a) // abs(b)
        return ("num", q if (a < 0) == (b < 0) else -q)
    return node


# ---------------------------------------------------------------------------
# Code emission

Resolver = Callable[[str], int]


@dataclass
class Item:
    build: Callable[[Resolver], int]
    source: str
    row: int | None = None   # editor row (1-based) of the BASIC line that produced it


class Emitter:
    def __init__(self) -> None:
        self.items: list[Item] = []
        self.labels: dict[str, int] = {}
        self.pending: tuple[int, str, int | None] | None = None
        self.source = ""
        self.row: int | None = None

    def half(self, half: int) -> None:
        if self.pending is None:
            self.pending = (half, self.source, self.row)
        else:
            first, source, row = self.pending
            self.pending = None
            word = pack_halves(first, half)
            self.items.append(Item(lambda r, w=word: w, source, row))

    def flush(self) -> None:
        if self.pending is not None:
            first, source, row = self.pending
            self.pending = None
            word = pack_halves(first, HNO)
            self.items.append(Item(lambda r, w=word: w, source, row))

    def word(self, build: Callable[[Resolver], int] | int) -> None:
        self.flush()
        if isinstance(build, int):
            value = build
            self.items.append(Item(lambda r, w=value: w, self.source, self.row))
        else:
            self.items.append(Item(build, self.source, self.row))

    def label(self, name: str) -> None:
        self.flush()
        self.labels[name] = len(self.items)


@dataclass
class CompiledProgram:
    words: list[int]
    listing: list[tuple[int, int, str, str]]   # address, word, disassembly, source
    variables: dict[str, int]                   # numeric variable -> address
    work_register: int
    output_address: int                         # length word of the output text buffer
    output_capacity: int                        # characters (0 if the program never PRINTs)
    code_length: int
    data: dict[str, int] = field(default_factory=dict)
    rows: dict[int, int] = field(default_factory=dict)        # code address -> editor row
    row_starts: dict[int, int] = field(default_factory=dict)  # editor row -> first address
    line_numbers: dict[int, int | None] = field(default_factory=dict)  # row -> BASIC line no.
    string_variables: dict[str, int] = field(default_factory=dict)    # A$ -> address
    routines: list[str] = field(default_factory=list)                # run-time routines used

    def output_text(self, read: Callable[[int], int]) -> str:
        if not self.output_capacity:
            return ""
        return read_string(read, self.output_address, self.output_capacity)


# ---------------------------------------------------------------------------
# Compiler


class Compiler:
    def __init__(self, source: str):
        self.source = source
        self.e = Emitter()
        self.variables: set[str] = set()
        self.string_variables: set[str] = set()
        self.constants: set[int] = set()
        self.literals: dict[str, str] = {}      # text -> symbol
        self.cells: set[str] = set()            # run-time / scratch cells (1 word unless noted)
        self.temps = 0
        self.string_temps = 0                   # max per statement
        self.scratch = 0                        # max per statement
        self.ts_used = 0
        self.u_used = 0
        self.for_limits = 0
        self.labels_made = 0
        self.for_stack: list[tuple[tuple, int, str, str, str]] = []
        self.line_numbers: set[int] = set()
        self.uses_gosub = False
        self.uses_print = False
        self.routines: set[str] = set()
        self.w = 6

    @property
    def x(self) -> int:
        return (self.w + 1) & 7

    # ------------------------------------------------------------ symbols

    def new_label(self, prefix: str) -> str:
        self.labels_made += 1
        return f"{prefix}{self.labels_made}"

    @staticmethod
    def small(value: int) -> bool:
        return -32767 <= value <= 32767

    def check_range(self, value: int, where: str) -> None:
        if abs(value) > (1 << 31) - 1:
            raise BasicError(where, f"{value} does not fit in a 32-bit word")

    def var_symbol(self, name: str) -> str:
        self.variables.add(name)
        return f"V:{name}"

    def svar_symbol(self, name: str) -> str:
        self.string_variables.add(name)
        return f"S:{name}"

    def const_symbol(self, value: int) -> str:
        self.constants.add(value)
        return f"K:{value}"

    def literal_symbol(self, text: str) -> str:
        if text not in self.literals:
            self.literals[text] = f"Q:{len(self.literals)}"
        return self.literals[text]

    def temp_symbol(self, depth: int) -> str:
        self.temps = max(self.temps, depth + 1)
        return f"T:{depth}"

    def new_string_temp(self) -> str:
        self.ts_used += 1
        self.string_temps = max(self.string_temps, self.ts_used)
        return f"TS:{self.ts_used - 1}"

    def new_scratch(self) -> str:
        self.u_used += 1
        self.scratch = max(self.scratch, self.u_used)
        return f"U:{self.u_used - 1}"

    def cell(self, name: str) -> str:
        symbol = f"R:{name}"
        self.cells.add(symbol)
        return symbol

    # ------------------------------------------------------------ instruction helpers

    def move(self, dest: int, src: int) -> None:
        if dest != src:
            self.e.half(h4(0o71, a=dest, f4=3, b=dest))  # HXOR dest,dest -> 0
            self.e.half(h4(0o71, a=dest, f4=0, b=src))   # HOR  dest,src

    def mem_op(self, opcode: int, a: int, symbol: str, b: int = 0, k: int = 3) -> None:
        if symbol.startswith("R:"):
            self.cells.add(symbol)
        self.e.word(lambda r, o=opcode, a=a, s=symbol, b=b, k=k: f1(o, a=a, k=k, b=b, y=r(s)))

    def cell_op(self, opcode: int, a: int, name: str, b: int = 0) -> None:
        self.mem_op(opcode, a, self.cell(name), b=b)

    def indexed(self, opcode: int, a: int, b: int, k: int = 3) -> None:
        """opcode a, 0,Bb k  (operand address is the contents of Bb)."""
        self.e.word(f1(opcode, a=a, k=k, b=b, y=0))

    def const_op(self, opcode: int, a: int, value: int) -> None:
        self.e.word(f1(opcode, a=a, k=0, y=to_word(value) & 0xFFFF))

    def address_op(self, opcode: int, a: int, symbol: str) -> None:
        """opcode a, =address-of-symbol (k=0 constant)."""
        if symbol.startswith("R:"):
            self.cells.add(symbol)
        self.e.word(lambda r, o=opcode, a=a, s=symbol: f1(o, a=a, k=0, y=r(s)))

    def jump(self, label: str, condition: str | None = None) -> None:
        if condition is None:
            self.e.word(lambda r, lab=label: f3(0o53, a=0, f3=3, y=r(lab)))
        else:
            self.e.word(lambda r, lab=label, c=JUMP_ON[condition]: f3(0o53, a=c, f3=1, y=r(lab)))

    def jump_a(self, test: int, a: int, label: str) -> None:
        """JP / JN / JZ / JNZ on accumulator a."""
        self.e.word(lambda r, lab=label, t=test, a=a: f3(0o51, a=a, f3=t, y=r(lab)))

    def call(self, routine: str) -> None:
        """LBJ B7, routine (run-time library call)."""
        self.need(routine)
        self.e.word(lambda r, lab=f"RT:{routine}": f3(0o52, a=7, f3=0, y=r(lab)))

    def need(self, routine: str) -> None:
        if routine not in self.routines:
            self.routines.add(routine)
            for dependency in ROUTINE_NEEDS[routine]:
                self.need(dependency)

    def set_cell(self, name: str, value: int) -> None:
        self.const_op(LA, self.w, value)
        self.cell_op(SA, self.w, name)

    def set_cell_address(self, name: str, symbol: str) -> None:
        self.address_op(LA, self.w, symbol)
        self.cell_op(SA, self.w, name)

    # ------------------------------------------------------------ numeric expressions

    def operand_kind(self, node, where: str):
        """Classify a leaf usable directly by one instruction."""
        if node[0] == "num":
            self.check_range(node[1], where)
            if self.small(node[1]):
                return ("const", node[1])
            return ("mem", self.const_symbol(node[1]))
        if node[0] == "var":
            return ("mem", self.var_symbol(node[1]))
        if node[0] == "areg":
            return ("reg", node[1])
        return None

    def load(self, node, depth: int, where: str) -> None:
        """Evaluate a numeric node into the working register W."""
        w = self.w
        leaf = self.operand_kind(node, where)
        if leaf:
            kind, value = leaf
            if kind == "const":
                self.const_op(LA, w, value)
            elif kind == "mem":
                self.mem_op(LA, w, value)
            else:
                self.move(w, value)
            return
        kind = node[0]
        if kind == "neg":
            self.load(node[1], depth, where)
            self.e.half(h4(0o70, a=w, f4=2))  # HCP W
            return
        if kind == "len":
            self.mem_op(LA, w, self.string_source(node[1], where))   # length word
            return
        if kind == "asc":
            source = self.string_source(node[1], where)
            empty = self.new_label("E")
            self.mem_op(LA, w, source)
            self.jump_a(JZ, w, empty)             # ASC("") = 0
            self.address_op(LB, 1, source)
            self.set_cell("IDX", 0)
            self.call("GETC")
            self.cell_op(LA, w, "CHAR")
            self.e.label(empty)
            return
        if kind == "val":
            self.set_cell_address("SRC", self.string_source(node[1], where))
            self.call("STR2NUM")
            self.cell_op(LA, w, "NUM")
            return
        _, op, left, right = node
        right_leaf = self.operand_kind(right, where)
        if right_leaf is None:
            temp = self.temp_symbol(depth)
            self.load(right, depth + 1, where)
            self.mem_op(SA, w, temp)
            right_leaf = ("mem", temp)
            self.load(left, depth + 1, where)
        else:
            self.load(left, depth, where)
        self.apply(op, right_leaf)

    def sign_fill_pair(self) -> None:
        self.move(self.x, self.w)
        self.e.half(hb(0o66, a=self.x, count=31))  # HRS X,31: 0 or all ones

    def apply(self, op: str, operand) -> None:
        w = self.w
        kind, value = operand
        if op == "/":
            self.sign_fill_pair()
        if kind == "reg":
            f4 = {"+": 1, "-": 2}.get(op)
            if f4 is not None:
                self.e.half(h4(0o71, a=w, f4=f4, b=value))      # HA / HAN
            else:
                self.e.half(h4(0o74, a=w, f4=0 if op == "*" else 1, b=value))  # HM / HD
            return
        opcode = {"+": AA, "-": ANA, "*": M, "/": D}[op]
        if kind == "const":
            self.const_op(opcode, w, value)
        else:
            self.mem_op(opcode, w, value)

    def store(self, target) -> None:
        if target[0] == "var":
            self.mem_op(SA, self.w, self.var_symbol(target[1]))
        else:
            self.move(target[1], self.w)

    def compare(self, left, op: str, right, where: str) -> None:
        if is_string(left):
            a = self.string_source(left, where)
            b = self.string_source(right, where)
            self.set_cell_address("SRC", a)
            self.set_cell_address("DST", b)
            self.call("CMP")
            self.cell_op(LA, self.w, "NUM")
            self.const_op(C, self.w, 0)
            return
        right_leaf = self.operand_kind(right, where)
        if right_leaf is None:
            temp = self.temp_symbol(0)
            self.load(right, 1, where)
            self.mem_op(SA, self.w, temp)
            right_leaf = ("mem", temp)
            self.load(left, 1, where)
        else:
            self.load(left, 0, where)
        kind, value = right_leaf
        if kind == "reg":
            self.e.half(h4(0o74, a=self.w, f4=4, b=value))  # HC W, X
        elif kind == "const":
            self.const_op(C, self.w, value)
        else:
            self.mem_op(C, self.w, value)

    # ------------------------------------------------------------ string expressions

    def string_source(self, node, where: str) -> str:
        """Symbol of a string holding node's value (a temp if it must be built)."""
        if node[0] == "str":
            return self.literal_symbol(node[1])
        if node[0] == "svar":
            return self.svar_symbol(node[1])
        temp = self.new_string_temp()
        self.build_string(node, temp, where)
        return temp

    def copy_call(self, dest: str, source: str, start=None, count=None, at=None) -> None:
        """COPY count characters of source from start to dest at; None = defaults."""
        if start is None:
            self.set_cell("FROM", 0)
        if count is None:
            self.mem_op(LA, self.w, source)          # whole length
            self.cell_op(SA, self.w, "COUNT")
        if at is None:
            self.set_cell("AT", 0)
        self.set_cell_address("SRC", source)
        self.set_cell_address("DST", dest)
        self.call("COPY")

    def build_string(self, node, dest: str, where: str) -> None:
        kind = node[0]
        w = self.w
        if kind in ("str", "svar"):
            self.copy_call(dest, self.string_source(node, where))
        elif kind == "cat":
            self.build_string(node[1], dest, where)
            source = self.string_source(node[2], where)
            self.mem_op(LA, w, dest)                 # append at the current length
            self.cell_op(SA, w, "AT")
            self.copy_call(dest, source, at=True)
        elif kind == "chr":
            self.load(node[1], 0, where)
            self.cell_op(SA, w, "CHAR")
            self.const_op(LA, w, 1)
            self.mem_op(SA, w, dest)                 # length 1
            self.address_op(LB, 1, dest)
            self.set_cell("IDX", 0)
            self.call("PUTC")
        elif kind == "strfn":
            self.load(node[1], 0, where)
            self.cell_op(SA, w, "NUM")
            self.set_cell_address("DST", dest)
            self.call("NUM2STR")
        elif kind in ("left", "right", "mid"):
            source = self.string_source(node[1], where)
            n_cell = self.new_scratch()
            if kind == "mid":
                start = self.new_scratch()
                self.load(node[2], 0, where)
                self.mem_op(SA, w, start)
                if node[3] is None:
                    self.const_op(LA, w, STRING_MAX)
                else:
                    self.load(node[3], 0, where)
                self.mem_op(SA, w, n_cell)
                self.mem_op(LA, w, start)
                self.const_op(ANA, w, 1)             # BASIC positions start at 1
            else:
                self.load(node[2], 0, where)
                self.mem_op(SA, w, n_cell)
                if kind == "left":
                    self.const_op(LA, w, 0)
                else:
                    self.mem_op(LA, w, source)
                    self.mem_op(ANA, w, n_cell)      # start = LEN - n
            self.cell_op(SA, w, "FROM")
            self.mem_op(LA, w, n_cell)
            self.cell_op(SA, w, "COUNT")
            self.copy_call(dest, source, start=True, count=True)
        else:
            raise BasicError(where, "not a string expression")

    # ------------------------------------------------------------ statements

    def statement(self, p: Parser) -> None:
        self.ts_used = 0
        self.u_used = 0
        where = p.where
        token = p.tok
        if token.kind == "eol":
            return
        if token.kind == "kw":
            keyword = p.take().text
            handler = getattr(self, f"st_{keyword.lower()}", None)
            if handler is None:
                raise BasicError(where, f"{keyword} cannot start a statement")
            handler(p)
        elif token.kind in ("name", "areg", "svar"):
            self.st_let(p)
        else:
            raise BasicError(where, f"unexpected {token.text!r}")

    def st_let(self, p: Parser) -> None:
        target = p.target()
        p.expect("=")
        value = p.expression()
        if target[0] == "svar":
            p.stringy(value, f"{target[1]} =")
            dest = self.svar_symbol(target[1])
            if value[0] in ("str", "svar"):
                self.copy_call(dest, self.string_source(value, p.where))
            else:
                temp = self.string_source(value, p.where)
                self.copy_call(dest, temp)
            return
        p.numeric(value, f"{target[1]} =" if target[0] == "var" else "ARegX =")
        self.load(value, 0, p.where)
        self.store(target)

    def put_char(self, code: int) -> None:
        self.set_cell("CHAR", code)
        self.call("PUTOUT")

    def st_print(self, p: Parser) -> None:
        self.uses_print = True
        newline = True
        while p.tok.kind != "eol":
            value = p.expression()
            if is_string(value):
                self.set_cell_address("SRC", self.string_source(value, p.where))
                self.call("PRINTSTR")
            else:
                self.load(value, 0, p.where)
                self.cell_op(SA, self.w, "NUM")
                self.call("PRINTNUM")
            newline = True
            if p.accept(";"):
                newline = False
            elif p.accept(","):
                self.put_char(9)                     # tab
                newline = False
            else:
                break
        if newline:
            self.put_char(10)

    def st_input(self, p: Parser) -> None:
        raise BasicError(p.where, "INPUT is not supported (there is no input device yet)")

    def st_goto(self, p: Parser) -> None:
        number = p.line_number()
        self.line_numbers.add(number)
        self.jump(f"L{number}")

    def st_gosub(self, p: Parser) -> None:
        self.uses_gosub = True
        number = p.line_number()
        self.line_numbers.add(number)
        back = self.new_label("R")
        w = self.w
        self.e.word(lambda r, lab=back: f1(LA, a=w, k=0, y=r(lab)))  # LA W, =return address
        self.mem_op(SXB, w, "STACK", b=5)                            # push; B5 += 1
        self.jump(f"L{number}")
        self.e.label(back)

    def st_return(self, p: Parser) -> None:
        self.uses_gosub = True
        self.const_op(ANB, 5, 1)                                      # B5 -= 1
        self.mem_op(LB, 4, "STACK", b=5)                              # B4 <- return address
        self.e.word(f3(0o52, a=0, f3=2, b=4, sy=0))                   # JS =0+B4

    def st_end(self, p: Parser) -> None:
        self.e.half(HALT_HALF)
        self.e.flush()

    def st_stop(self, p: Parser) -> None:
        if p.tok.kind != "num":
            self.st_end(p)                                   # plain STOP: HALT
            return
        switch = p.take().value
        if not 5 <= switch <= 7:
            raise BasicError(p.where, f"STOP {switch}: the stop switches are 5-7")
        resume = self.new_label("C")
        # JSC n, resume: set -> stop (continue at resume on restart); not set -> next
        self.e.word(lambda r, lab=resume, n=switch: f3(0o53, a=n, f3=3, y=r(lab)))
        self.e.label(resume)

    def switch_test(self, p: Parser) -> tuple[int, bool] | None:
        """[NOT] JUMPn followed by THEN/GOTO: (n, negated), consuming it; else None."""
        i, negated = p.i, False
        if p.tokens[i].kind == "name" and p.tokens[i].text == "NOT":
            negated, i = True, i + 1
        token = p.tokens[i]
        match = re.fullmatch(r"JUMP(\d+)", token.text) if token.kind == "name" else None
        if match is None:
            if negated:
                raise BasicError(p.where, "NOT is only for a jump switch: IF NOT JUMPn THEN")
            return None
        nxt = p.tokens[i + 1]
        if not (nxt.kind == "kw" and nxt.text in ("THEN", "GOTO")):
            return None                       # e.g. a variable JUMP1 compared with =
        number = int(match.group(1))
        if not 1 <= number <= 3:
            raise BasicError(p.where, f"{token.text}: the jump switches are JUMP1-JUMP3")
        p.i = i + 1
        return number, negated

    def jump_switch(self, switch: int, label: str) -> None:
        """JC switch, label: jump if console jump switch is set."""
        self.e.word(lambda r, lab=label, n=switch: f3(0o53, a=n, f3=3, y=r(lab)))

    def st_if_switch(self, p: Parser, switch: int, negated: bool) -> None:
        if p.accept("GOTO"):
            number = p.line_number()
        else:
            p.expect("THEN")
            number = p.line_number() if p.tok.kind == "num" else None
        target = f"L{number}" if number is not None else None
        if number is not None:
            self.line_numbers.add(number)
        if target is not None and not negated:
            self.jump_switch(switch, target)                 # JC n, line
            return
        skip = self.new_label("S")
        if negated:
            self.jump_switch(switch, skip)                   # set: skip over it
        else:
            body = self.new_label("S")
            self.jump_switch(switch, body)                   # set: do it
            self.jump(skip)                                  # not set: skip
            self.e.label(body)
        if target is not None:
            self.jump(target)
        else:
            self.statement(p)
        self.e.label(skip)

    def st_if(self, p: Parser) -> None:
        switch = self.switch_test(p)
        if switch is not None:
            self.st_if_switch(p, *switch)
            return
        left = p.expression()
        token = p.take()
        if token.kind != "op" or token.text not in JUMP_ON:
            raise BasicError(p.where, "expected = <> < <= > or >= in IF")
        op = token.text
        right = p.expression()
        if is_string(left) != is_string(right):
            raise BasicError(p.where, "type mismatch: IF compares a string with a number")
        if p.accept("GOTO"):
            number = p.line_number()
        else:
            p.expect("THEN")
            number = p.line_number() if p.tok.kind == "num" else None
        self.compare(left, op, right, p.where)
        if number is not None:
            self.line_numbers.add(number)
            self.jump(f"L{number}", op)
            return
        skip = self.new_label("S")
        self.jump(skip, INVERSE[op])
        self.statement(p)
        self.e.label(skip)

    def st_for(self, p: Parser) -> None:
        var = p.target()
        if var[0] == "svar":
            raise BasicError(p.where, "FOR needs a numeric variable")
        p.expect("=")
        start = p.numeric(p.expression(), "FOR")
        p.expect("TO")
        limit = p.numeric(p.expression(), "TO")
        step = 1
        if p.accept("STEP"):
            node = p.expression()
            if node[0] != "num" or node[1] == 0:
                raise BasicError(p.where, "STEP must be a non-zero constant")
            step = node[1]
            self.check_range(step, p.where)
        self.load(start, 0, p.where)
        self.store(var)
        limit_symbol = f"F:{self.for_limits}"
        self.for_limits += 1
        self.load(limit, 0, p.where)
        self.mem_op(SA, self.w, limit_symbol)
        top, done = self.new_label("F"), self.new_label("X")
        self.e.label(top)
        self.load(var, 0, p.where)
        self.mem_op(C, self.w, limit_symbol)
        self.jump(done, ">" if step > 0 else "<")
        self.for_stack.append((var, step, top, done, p.where))

    def st_next(self, p: Parser) -> None:
        if not self.for_stack:
            raise BasicError(p.where, "NEXT without FOR")
        var, step, top, done, _ = self.for_stack.pop()
        if p.tok.kind in ("name", "areg"):
            named = p.target()
            if named != var:
                raise BasicError(p.where, f"NEXT {p.tokens[p.i - 1].text} does not match FOR")
        self.load(("bin", "+", var, ("num", step)), 0, p.where)
        self.store(var)
        self.jump(top)
        self.e.label(done)

    def st_then(self, p: Parser) -> None:
        raise BasicError(p.where, "THEN without IF")

    # ------------------------------------------------------------ run-time library
    #
    # Calls: LBJ B7, routine.  Each routine saves B7 in its own LINK cell, so
    # routines can call one another (no recursion). Arguments and results are
    # passed in R: cells. B1 = string base for GETC / PUTC.

    def enter(self, name: str) -> None:
        self.e.label(f"RT:{name}")
        self.e.source = f"(run-time {name})"
        self.cell_op(SB, 7, f"{name}.LINK")

    def leave(self, name: str) -> None:
        self.cell_op(LB, 7, f"{name}.LINK")
        self.e.word(f3(0o52, a=0, f3=2, b=7, sy=0))       # JS =0+B7

    def char_address(self) -> None:
        """B2 <- B1 + 1 + IDX/4 (word);  B6 <- (IDX mod 4) * 2 (jump-table offset)."""
        w = self.w
        self.cell_op(LA, w, "IDX")
        self.e.half(hb(0o64, a=w, count=2))               # HRZ W,2   -> IDX / 4
        self.const_op(AA, w, 1)                           # skip the length word
        self.cell_op(SB, 1, "TMP")
        self.cell_op(AA, w, "TMP")                        # + string base (B1)
        self.cell_op(SA, w, "TMP")
        self.cell_op(LB, 2, "TMP")
        self.cell_op(LA, w, "IDX")
        self.e.word(lambda r, s=self.const_symbol(3), w=w: f2(f=1, a=w, f2=5, y=r(s)))  # LLP W,3
        self.e.half(hb(0o62, a=w, count=1))               # HLC W,1   -> * 2
        self.cell_op(SA, w, "TMP")
        self.cell_op(LB, 6, "TMP")

    def rt_GETC(self) -> None:
        """CHAR <- character IDX of the string at B1 (k = 7, 6, 5, 4 by byte)."""
        w = self.w
        self.enter("GETC")
        self.char_address()
        self.e.word(lambda r: f3(0o52, a=0, f3=2, b=6, sy=r("rt_gtab")))   # JS =table+B6
        self.e.label("rt_gtab")
        for k in (7, 6, 5, 4):
            self.indexed(LA, w, 2, k=k)
            self.jump("rt_gdone")
        self.e.label("rt_gdone")
        self.cell_op(SA, w, "CHAR")
        self.leave("GETC")

    def rt_PUTC(self) -> None:
        """Character IDX of the string at B1 <- CHAR (one byte, others unchanged)."""
        w = self.w
        self.enter("PUTC")
        self.char_address()
        self.cell_op(LA, w, "CHAR")
        self.e.word(lambda r: f3(0o52, a=0, f3=2, b=6, sy=r("rt_ptab")))
        self.e.label("rt_ptab")
        for k in (7, 6, 5, 4):
            self.indexed(SA, w, 2, k=k)
            self.jump("rt_pdone")
        self.e.label("rt_pdone")
        self.leave("PUTC")

    def rt_PUTOUT(self) -> None:
        """Append CHAR to the output text (B3 = count, kept in OUT's length word)."""
        w = self.w
        self.enter("PUTOUT")
        self.cell_op(SB, 3, "PO.T")
        self.cell_op(LA, w, "PO.T")
        self.const_op(C, w, OUTPUT_CHARS)
        self.jump("rt_pofull", ">=")
        self.cell_op(SA, w, "IDX")
        self.address_op(LB, 1, "OUT")
        self.call("PUTC")
        self.const_op(AB, 3, 1)
        self.mem_op(SB, 3, "OUT")
        self.e.label("rt_pofull")
        self.leave("PUTOUT")

    def rt_PRINTSTR(self) -> None:
        """Output the string whose address is in SRC."""
        w = self.w
        self.enter("PRINTSTR")
        self.cell_op(LB, 1, "SRC")
        self.indexed(LA, w, 1)
        self.cell_op(SA, w, "PS.LEN")
        self.set_cell("PS.I", 0)
        self.e.label("rt_psloop")
        self.cell_op(LA, w, "PS.I")
        self.cell_op(C, w, "PS.LEN")
        self.jump("rt_psdone", ">=")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "SRC")
        self.call("GETC")
        self.call("PUTOUT")
        self.cell_op(LA, w, "PS.I")
        self.const_op(AA, w, 1)
        self.cell_op(SA, w, "PS.I")
        self.jump("rt_psloop")
        self.e.label("rt_psdone")
        self.leave("PRINTSTR")

    def rt_PRINTNUM(self) -> None:
        """Output NUM in decimal."""
        self.enter("PRINTNUM")
        self.set_cell_address("DST", "NBUF")
        self.call("NUM2STR")
        self.set_cell_address("SRC", "NBUF")
        self.call("PRINTSTR")
        self.leave("PRINTNUM")

    def rt_NUM2STR(self) -> None:
        """String at DST <- decimal text of NUM (D by 10 for each digit)."""
        w, x = self.w, self.x
        self.enter("NUM2STR")
        self.set_cell("N.AT", 0)
        self.set_cell("N.ND", 0)
        self.cell_op(LA, w, "NUM")
        self.jump_a(JZ, w, "rt_nzero")
        self.jump_a(JP, w, "rt_npos")
        self.e.half(h4(0o70, a=w, f4=2))                  # HCP W: magnitude
        self.cell_op(SA, w, "NUM")
        self.set_cell("CHAR", 45)                         # '-'
        self.set_cell("IDX", 0)
        self.cell_op(LB, 1, "DST")
        self.call("PUTC")
        self.set_cell("N.AT", 1)
        self.jump("rt_npos")
        self.e.label("rt_nzero")
        self.set_cell("NUM", 0)                           # -0 prints as 0
        self.e.label("rt_npos")
        self.e.label("rt_ndig")
        self.cell_op(LA, w, "NUM")
        self.const_op(LA, x, 0)                           # high word of the dividend
        self.const_op(D, w, 10)                           # W = quotient, X = remainder
        self.cell_op(SA, w, "NUM")
        self.cell_op(LB, 6, "N.ND")
        self.cell_op(SA, x, "N.DIG", b=6)                 # digit[nd] = remainder
        self.cell_op(LA, w, "N.ND")
        self.const_op(AA, w, 1)
        self.cell_op(SA, w, "N.ND")
        self.cell_op(LA, w, "NUM")
        self.jump_a(JNZ, w, "rt_ndig")
        self.e.label("rt_nout")                           # digits come out highest first
        self.cell_op(LA, w, "N.ND")
        self.const_op(ANA, w, 1)
        self.cell_op(SA, w, "N.ND")
        self.cell_op(LB, 6, "N.ND")
        self.cell_op(LA, w, "N.DIG", b=6)
        self.const_op(AA, w, 48)                          # '0'
        self.cell_op(SA, w, "CHAR")
        self.cell_op(LA, w, "N.AT")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "DST")
        self.call("PUTC")
        self.cell_op(LA, w, "N.AT")
        self.const_op(AA, w, 1)
        self.cell_op(SA, w, "N.AT")
        self.cell_op(LA, w, "N.ND")
        self.jump_a(JNZ, w, "rt_nout")
        self.cell_op(LB, 1, "DST")
        self.cell_op(LA, w, "N.AT")
        self.indexed(SA, w, 1)                            # length word
        self.leave("NUM2STR")

    def rt_STR2NUM(self) -> None:
        """NUM <- value of the decimal text at SRC (optional '-', stops at a non-digit)."""
        w = self.w
        self.enter("STR2NUM")
        self.set_cell("V.ACC", 0)
        self.set_cell("V.I", 0)
        self.set_cell("V.NEG", 0)
        self.cell_op(LB, 1, "SRC")
        self.indexed(LA, w, 1)
        self.cell_op(SA, w, "V.LEN")
        self.jump_a(JZ, w, "rt_vdone")
        self.set_cell("IDX", 0)
        self.cell_op(LB, 1, "SRC")
        self.call("GETC")
        self.cell_op(LA, w, "CHAR")
        self.const_op(C, w, 45)
        self.jump("rt_vloop", "<>")
        self.set_cell("V.NEG", 1)
        self.set_cell("V.I", 1)
        self.e.label("rt_vloop")
        self.cell_op(LA, w, "V.I")
        self.cell_op(C, w, "V.LEN")
        self.jump("rt_vdone", ">=")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "SRC")
        self.call("GETC")
        self.cell_op(LA, w, "CHAR")
        self.const_op(C, w, 48)
        self.jump("rt_vdone", "<")
        self.const_op(C, w, 57)
        self.jump("rt_vdone", ">")
        self.const_op(ANA, w, 48)
        self.cell_op(SA, w, "V.D")
        self.cell_op(LA, w, "V.ACC")
        self.const_op(M, w, 10)                           # low word of the product in W
        self.cell_op(AA, w, "V.D")
        self.cell_op(SA, w, "V.ACC")
        self.cell_op(LA, w, "V.I")
        self.const_op(AA, w, 1)
        self.cell_op(SA, w, "V.I")
        self.jump("rt_vloop")
        self.e.label("rt_vdone")
        self.cell_op(LA, w, "V.ACC")
        self.cell_op(SA, w, "NUM")
        self.cell_op(LA, w, "V.NEG")
        self.jump_a(JZ, w, "rt_vret")
        self.cell_op(LA, w, "V.ACC")
        self.e.half(h4(0o70, a=w, f4=2))                  # HCP: negate
        self.cell_op(SA, w, "NUM")
        self.e.label("rt_vret")
        self.leave("STR2NUM")

    def rt_COPY(self) -> None:
        """DST[AT..] <- SRC[FROM..FROM+COUNT), clamped; DST length <- AT + COUNT."""
        w = self.w
        self.enter("COPY")
        self.cell_op(LA, w, "FROM")
        self.jump_a(JP, w, "rt_c1")
        self.cell_op(LA, w, "COUNT")                      # FROM < 0: shorten COUNT
        self.cell_op(AA, w, "FROM")
        self.cell_op(SA, w, "COUNT")
        self.set_cell("FROM", 0)
        self.e.label("rt_c1")
        self.cell_op(LB, 1, "SRC")
        self.indexed(LA, w, 1)                            # LEN(SRC)
        self.cell_op(ANA, w, "FROM")
        self.cell_op(C, w, "COUNT")
        self.jump("rt_c2", ">=")
        self.cell_op(SA, w, "COUNT")                      # no more than is there
        self.e.label("rt_c2")
        self.const_op(LA, w, STRING_MAX)
        self.cell_op(ANA, w, "AT")
        self.cell_op(C, w, "COUNT")
        self.jump("rt_c3", ">=")
        self.cell_op(SA, w, "COUNT")                      # no more than fits
        self.e.label("rt_c3")
        self.cell_op(LA, w, "COUNT")
        self.jump_a(JP, w, "rt_c4")
        self.set_cell("COUNT", 0)
        self.e.label("rt_c4")
        self.cell_op(LA, w, "AT")
        self.cell_op(AA, w, "COUNT")
        self.cell_op(LB, 1, "DST")
        self.indexed(SA, w, 1)                            # new length
        self.e.label("rt_cloop")
        self.cell_op(LA, w, "COUNT")
        self.jump_a(JZ, w, "rt_cdone")
        self.cell_op(LA, w, "FROM")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "SRC")
        self.call("GETC")
        self.cell_op(LA, w, "AT")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "DST")
        self.call("PUTC")
        for name, delta in (("FROM", 1), ("AT", 1), ("COUNT", -1)):
            self.cell_op(LA, w, name)
            self.const_op(AA, w, delta)
            self.cell_op(SA, w, name)
        self.jump("rt_cloop")
        self.e.label("rt_cdone")
        self.leave("COPY")

    def rt_CMP(self) -> None:
        """NUM <- -1 / 0 / 1 comparing strings SRC and DST (character codes, then length)."""
        w = self.w
        self.enter("CMP")
        self.cell_op(LB, 1, "SRC")
        self.indexed(LA, w, 1)
        self.cell_op(SA, w, "K.LA")
        self.cell_op(LB, 1, "DST")
        self.indexed(LA, w, 1)
        self.cell_op(SA, w, "K.LB")
        self.set_cell("K.I", 0)
        self.e.label("rt_kloop")
        self.cell_op(LA, w, "K.I")
        self.cell_op(C, w, "K.LA")
        self.jump("rt_kend", "=")
        self.cell_op(C, w, "K.LB")
        self.jump("rt_kend", "=")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "SRC")
        self.call("GETC")
        self.cell_op(LA, w, "CHAR")
        self.cell_op(SA, w, "K.CA")
        self.cell_op(LA, w, "K.I")
        self.cell_op(SA, w, "IDX")
        self.cell_op(LB, 1, "DST")
        self.call("GETC")
        self.cell_op(LA, w, "K.CA")
        self.cell_op(C, w, "CHAR")
        self.jump("rt_klt", "<")
        self.jump("rt_kgt", ">")
        self.cell_op(LA, w, "K.I")
        self.const_op(AA, w, 1)
        self.cell_op(SA, w, "K.I")
        self.jump("rt_kloop")
        self.e.label("rt_kend")
        self.cell_op(LA, w, "K.LA")
        self.cell_op(C, w, "K.LB")
        self.jump("rt_klt", "<")
        self.jump("rt_kgt", ">")
        self.const_op(LA, w, 0)
        self.jump("rt_kout")
        self.e.label("rt_klt")
        self.const_op(LA, w, -1)
        self.jump("rt_kout")
        self.e.label("rt_kgt")
        self.const_op(LA, w, 1)
        self.e.label("rt_kout")
        self.cell_op(SA, w, "NUM")
        self.leave("CMP")

    # ------------------------------------------------------------ driver

    def parse_lines(self) -> list[tuple[int | None, str, list[Parser], int]]:
        lines = []
        seen: set[int] = set()
        for index, raw in enumerate(self.source.splitlines(), start=1):
            text = raw.strip()
            if not text:
                continue
            match = re.match(r"(\d+)\s*(.*)", text)
            number = int(match.group(1)) if match else None
            body = match.group(2) if match else text
            where = f"line {number}" if number is not None else f"row {index}"
            if number is not None:
                if number in seen:
                    raise BasicError(where, "duplicate line number")
                seen.add(number)
            tokens = tokenize(body, where)
            statements, current = [], []
            for token in tokens:
                if token.kind == "op" and token.text == ":":
                    statements.append(current + [Token("eol", "")])
                    current = []
                elif token.kind == "eol":
                    statements.append(current + [token])
                else:
                    current.append(token)
            lines.append((number, text, [Parser(s, where) for s in statements], index))
        return lines

    def choose_work_register(self, lines) -> None:
        used: set[int] = set()
        for _, _, parsers, _ in lines:
            for p in parsers:
                for token in p.tokens:
                    if token.kind == "areg":
                        used.add(token.value)
        for w in range(6, -1, -1):
            if w not in used and w + 1 not in used:
                self.w = w
                return
        raise BasicError("", "every A register pair is named by ARegX; the compiler needs "
                             "two consecutive free registers")

    def compile(self) -> CompiledProgram:
        lines = self.parse_lines()
        self.choose_work_register(lines)
        defined = {number for number, _, _, _ in lines if number is not None}

        body = Emitter()
        self.e = body
        for number, text, parsers, row in lines:
            self.e.source = text
            self.e.row = row
            if number is not None:
                self.e.label(f"L{number}")
            for p in parsers:
                self.statement(p)
                if p.tok.kind != "eol":
                    raise BasicError(p.where, f"unexpected {p.tok.text!r}")
        if self.for_stack:
            raise BasicError(self.for_stack[-1][4], "FOR without NEXT")
        self.e.source = "(end of program)"
        self.e.row = None
        self.e.half(HALT_HALF)
        self.e.flush()
        missing = sorted(self.line_numbers - defined)
        if missing:
            raise BasicError("", f"GOTO/GOSUB/THEN to undefined line {missing[0]}")

        # run-time library, only the routines this program uses
        emitted: list[str] = []
        while True:
            pending = [name for name in ROUTINE_NEEDS if name in self.routines
                       and name not in emitted]
            if not pending:
                break
            for name in pending:
                getattr(self, f"rt_{name}")()
                emitted.append(name)

        # prologue (always at address 0): initialise pointers the program uses
        prologue = Emitter()
        prologue.source = "(setup)"
        if self.uses_print:
            prologue.word(f1(LB, a=3, k=0, y=0))
            prologue.word(f1(LA, a=self.w, k=0, y=0))
            w = self.w
            prologue.word(lambda r, w=w: f1(SA, a=w, k=3, y=r("OUT")))   # empty output text
        if self.uses_gosub:
            prologue.word(f1(LB, a=5, k=0, y=0))
        offset = len(prologue.items)
        items = prologue.items + body.items
        labels = {name: index + offset for name, index in body.labels.items()}

        # data layout after the code
        address = len(items)
        data: dict[str, int] = {}
        initial: dict[int, int] = {}

        def place(symbol: str, size: int = 1, words: list[int] | None = None) -> None:
            nonlocal address
            data[symbol] = address
            for i, value in enumerate(words or []):
                initial[address + i] = value
            address += size

        for value in sorted(self.constants):
            place(f"K:{value}", words=[to_word(value)])
        for text, symbol in self.literals.items():
            words = pack_string(text)
            place(symbol, len(words), words)
        for name in sorted(self.variables):
            place(f"V:{name}")
        for name in sorted(self.string_variables):
            place(f"S:{name}", STRING_WORDS)
        for i in range(self.temps):
            place(f"T:{i}")
        for i in range(self.for_limits):
            place(f"F:{i}")
        for i in range(self.scratch):
            place(f"U:{i}")
        for i in range(self.string_temps):
            place(f"TS:{i}", STRING_WORDS)
        for symbol in sorted(self.cells):
            place(symbol, 10 if symbol == "R:N.DIG" else 1)
        if "NUM2STR" in self.routines:
            place("NBUF", STRING_WORDS)
        place("STACK", STACK_WORDS if self.uses_gosub else 0)
        place("OUT", (1 + OUTPUT_CHARS // 4) if self.uses_print else 0)
        if address > MAX_ADDRESS:
            raise BasicError("", f"program and data need {address} words; limit is {MAX_ADDRESS}")

        def resolve(symbol: str) -> int:
            if symbol in labels:
                return labels[symbol]
            return data[symbol]

        words = [item.build(resolve) for item in items]
        listing = [(i, w, disassemble(w), item.source) for i, (w, item) in
                   enumerate(zip(words, items))]
        rows = {i: item.row for i, item in enumerate(items) if item.row is not None}
        row_starts: dict[int, int] = {}
        for code_address, row in rows.items():
            row_starts.setdefault(row, code_address)
        image = list(words)
        image.extend([0] * (address - len(image)))
        for location, value in initial.items():
            image[location] = value
        return CompiledProgram(
            words=image,
            listing=listing,
            variables={name: data[f"V:{name}"] for name in sorted(self.variables)},
            work_register=self.w,
            output_address=data["OUT"],
            output_capacity=OUTPUT_CHARS if self.uses_print else 0,
            code_length=len(words),
            data=data,
            rows=rows,
            row_starts=row_starts,
            line_numbers={row: number for number, _, _, row in lines},
            string_variables={name: data[f"S:{name}"] for name in sorted(self.string_variables)},
            routines=emitted,
        )


def compile_basic(source: str) -> CompiledProgram:
    """Compile BASIC source to a memory image that starts at address 0."""
    return Compiler(source).compile()


def describe_value(word: int) -> str:
    return f"{to_int(word)} ({word:011o})"
