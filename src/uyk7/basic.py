"""A small BASIC compiler that generates AN/UYK-7 machine code.

The program always starts at address 0. Code comes first, then the data area:
constants, variables, temporaries, FOR limits, the GOSUB return stack and the
PRINT output buffer.

Language
    [line] statement [: statement ...]
    LET v = expr        (LET optional)      v is a variable or ARegX (X = 0-7)
    PRINT expr [, expr ...]                 values go to the output buffer
    IF expr relop expr THEN line | statement     relop: = <> < <= > >=
    GOTO line   GOSUB line   RETURN
    FOR v = expr TO expr [STEP constant]   ...   NEXT [v]
    END   STOP                              compile to HALT
    REM ...                                 comment
Expressions: integers, variables, ARegX, + - * / (truncating), unary -, ( ).

Register use
    ARegX is the real accumulator AX. The compiler needs a working pair
    (W, W+1) for arithmetic (M and D use the pair); it takes the highest pair
    the program does not name with ARegX.  B3 = PRINT pointer,
    B4 = RETURN target, B5 = GOSUB stack pointer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .isa import (
    HNO,
    disassemble,
    encode_format_i as f1,
    encode_format_iii as f3,
    encode_format_iv_a as h4,
    encode_format_iv_b as hb,
    pack_halves,
)
from .word import to_int, to_word

MAX_ADDRESS = 1 << 13          # y field reach without a base register
STACK_WORDS = 16
OUTPUT_WORDS = 64

# opcodes
LA, LB, ANB, SA, SXB, AA, ANA, M, D, C = 0o10, 0o20, 0o22, 0o24, 0o25, 0o14, 0o13, 0o40, 0o41, 0o44
HALT_HALF = h4(0o77, f4=6)
JUMP_ON = {"=": 1, "<>": 0, ">": 2, ">=": 3, "<": 4, "<=": 5}      # f=53 f3=1, a = condition
INVERSE = {"=": "<>", "<>": "=", ">": "<=", ">=": "<", "<": ">=", "<=": ">"}


class BasicError(Exception):
    def __init__(self, line: str, message: str):
        super().__init__(f"{line}: {message}" if line else message)
        self.line = line
        self.message = message


# ---------------------------------------------------------------------------
# Tokens

TOKEN_RE = re.compile(r"""
    (?P<ws>\s+)
  | (?P<num>\d+)
  | (?P<areg>AREG\d+)
  | (?P<name>[A-Z][A-Z0-9]*)
  | (?P<op><>|<=|>=|[-+*/()=<>,:])
""", re.VERBOSE | re.IGNORECASE)

KEYWORDS = {"LET", "PRINT", "IF", "THEN", "GOTO", "GOSUB", "RETURN", "FOR", "TO", "STEP",
            "NEXT", "END", "STOP", "REM"}


@dataclass
class Token:
    kind: str   # num, areg, name, kw, op, eol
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
        word = match.group().upper()
        if kind == "ws":
            continue
        if kind == "num":
            tokens.append(Token("num", word, int(word)))
        elif kind == "areg":
            number = int(word[4:])
            if number > 7:
                raise BasicError(where, f"{match.group()}: only ARegX with X = 0-7 exists")
            tokens.append(Token("areg", word, number))
        elif kind == "name":
            if word == "REM":
                break
            tokens.append(Token("kw" if word in KEYWORDS else "name", word))
        else:
            tokens.append(Token("op", word))
    tokens.append(Token("eol", ""))
    return tokens


# ---------------------------------------------------------------------------
# Expressions: ("num", v) ("var", name) ("areg", n) ("neg", e) ("bin", op, l, r)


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

    def error(self, message: str) -> BasicError:
        return BasicError(self.where, message)

    def expression(self):
        node = self.term()
        while self.tok.kind == "op" and self.tok.text in "+-":
            op = self.take().text
            node = fold(("bin", op, node, self.term()))
        return node

    def term(self):
        node = self.unary()
        while self.tok.kind == "op" and self.tok.text in "*/":
            op = self.take().text
            node = fold(("bin", op, node, self.unary()), self.where)
        return node

    def unary(self):
        if self.accept("-"):
            inner = self.unary()
            return ("num", -inner[1]) if inner[0] == "num" else ("neg", inner)
        if self.accept("+"):
            return self.unary()
        return self.primary()

    def primary(self):
        token = self.take()
        if token.kind == "num":
            return ("num", token.value)
        if token.kind == "name":
            return ("var", token.text)
        if token.kind == "areg":
            return ("areg", token.value)
        if token.kind == "op" and token.text == "(":
            node = self.expression()
            self.expect(")")
            return node
        raise BasicError(self.where, f"expected a value, found {token.text or 'end of line'!r}")

    def target(self):
        token = self.take()
        if token.kind == "name":
            return ("var", token.text)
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


def aregs_used(node, found: set[int]) -> None:
    kind = node[0]
    if kind == "areg":
        found.add(node[1])
    elif kind == "neg":
        aregs_used(node[1], found)
    elif kind == "bin":
        aregs_used(node[2], found)
        aregs_used(node[3], found)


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
    variables: dict[str, int]                   # BASIC variable -> address
    work_register: int
    output_address: int
    output_capacity: int
    code_length: int
    data: dict[str, int] = field(default_factory=dict)
    rows: dict[int, int] = field(default_factory=dict)        # code address -> editor row
    row_starts: dict[int, int] = field(default_factory=dict)  # editor row -> first address
    line_numbers: dict[int, int | None] = field(default_factory=dict)  # row -> BASIC line no.


# ---------------------------------------------------------------------------
# Compiler


@dataclass
class Statement:
    where: str
    parser: Parser


class Compiler:
    def __init__(self, source: str):
        self.source = source
        self.e = Emitter()
        self.variables: set[str] = set()
        self.constants: set[int] = set()
        self.temps = 0
        self.for_limits = 0
        self.labels_made = 0
        self.for_stack: list[tuple[tuple, int, str, str, str]] = []
        self.line_numbers: set[int] = set()
        self.uses_gosub = False
        self.uses_print = False
        self.w = 6

    # ------------------------------------------------------------ helpers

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

    def const_symbol(self, value: int) -> str:
        self.constants.add(value)
        return f"K:{value}"

    def temp_symbol(self, depth: int) -> str:
        self.temps = max(self.temps, depth + 1)
        return f"T:{depth}"

    # register-to-register moves and halfword ops
    def move(self, dest: int, src: int) -> None:
        if dest != src:
            self.e.half(h4(0o71, a=dest, f4=3, b=dest))  # HXOR dest,dest -> 0
            self.e.half(h4(0o71, a=dest, f4=0, b=src))   # HOR  dest,src

    def mem_op(self, opcode: int, a: int, symbol: str, b: int = 0) -> None:
        self.e.word(lambda r, o=opcode, a=a, s=symbol, b=b: f1(o, a=a, k=3, b=b, y=r(s)))

    def const_op(self, opcode: int, a: int, value: int) -> None:
        self.e.word(f1(opcode, a=a, k=0, y=to_word(value) & 0xFFFF))

    def jump(self, label: str, condition: str | None = None) -> None:
        if condition is None:
            self.e.word(lambda r, lab=label: f3(0o53, a=0, f3=3, y=r(lab)))
        else:
            self.e.word(lambda r, lab=label, c=JUMP_ON[condition]: f3(0o53, a=c, f3=1, y=r(lab)))

    # ------------------------------------------------------------ expressions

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
        """Evaluate node into the working register W."""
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
        if node[0] == "neg":
            self.load(node[1], depth, where)
            self.e.half(h4(0o70, a=w, f4=2))  # HCP W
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
        w, hi = self.w, (self.w + 1) & 7
        self.move(hi, w)
        self.e.half(hb(0o66, a=hi, count=31))  # HRS hi,31: 0 or all ones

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

    # ------------------------------------------------------------ statements

    def statement(self, p: Parser) -> None:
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
        elif token.kind in ("name", "areg"):
            self.st_let(p)
        else:
            raise BasicError(where, f"unexpected {token.text!r}")

    def st_let(self, p: Parser) -> None:
        target = p.target()
        p.expect("=")
        self.load(p.expression(), 0, p.where)
        self.store(target)

    def st_print(self, p: Parser) -> None:
        self.uses_print = True
        while True:
            self.load(p.expression(), 0, p.where)
            self.mem_op(SXB, self.w, "OUT", b=3)  # OUT + B3 <- W; B3 += 1
            if not p.accept(","):
                break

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

    st_stop = st_end

    def st_if(self, p: Parser) -> None:
        left = p.expression()
        token = p.take()
        if token.kind != "op" or token.text not in JUMP_ON:
            raise BasicError(p.where, "expected = <> < <= > or >= in IF")
        op = token.text
        right = p.expression()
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
        p.expect("=")
        start = p.expression()
        p.expect("TO")
        limit = p.expression()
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

    # ------------------------------------------------------------ driver

    def parse_lines(self) -> list[tuple[int | None, str, list[Parser]]]:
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
            # split on ':' into statements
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

        # prologue: initialise the pointers the program uses (always at address 0)
        prologue = Emitter()
        prologue.source = "(setup)"
        if self.uses_print:
            prologue.word(f1(LB, a=3, k=0, y=0))
        if self.uses_gosub:
            prologue.word(f1(LB, a=5, k=0, y=0))
        offset = len(prologue.items)
        items = prologue.items + body.items
        labels = {name: index + offset for name, index in body.labels.items()}

        # data layout after the code
        address = len(items)
        data: dict[str, int] = {}
        for value in sorted(self.constants):
            data[f"K:{value}"] = address
            address += 1
        for name in sorted(self.variables):
            data[f"V:{name}"] = address
            address += 1
        for i in range(self.temps):
            data[f"T:{i}"] = address
            address += 1
        for i in range(self.for_limits):
            data[f"F:{i}"] = address
            address += 1
        data["STACK"] = address
        address += STACK_WORDS if self.uses_gosub else 0
        data["OUT"] = address
        address += OUTPUT_WORDS if self.uses_print else 0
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
        for value in self.constants:
            image[data[f"K:{value}"]] = to_word(value)
        return CompiledProgram(
            words=image,
            listing=listing,
            variables={name: data[f"V:{name}"] for name in sorted(self.variables)},
            work_register=self.w,
            output_address=data["OUT"],
            output_capacity=OUTPUT_WORDS if self.uses_print else 0,
            code_length=len(words),
            data=data,
            rows=rows,
            row_starts=row_starts,
            line_numbers={row: number for number, _, _, row in lines},
        )


def compile_basic(source: str) -> CompiledProgram:
    """Compile BASIC source to a memory image that starts at address 0."""
    return Compiler(source).compile()


def describe_value(word: int) -> str:
    return f"{to_int(word)} ({word:011o})"
