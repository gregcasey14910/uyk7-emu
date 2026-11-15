"""Export the AN/UYK-7 instruction catalog to an Excel workbook.

Usage:  python tools/export_repertoire.py [output.xlsx]
Default output: docs/AN_UYK-7_Instruction_Table.xlsx

Everything comes from uyk7.repertoire.CATALOG, the same table the emulator
executes, so the spreadsheet always matches the code.
"""

from __future__ import annotations

import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from uyk7.isa import HALF_HANDLERS, WORD_HANDLERS
from uyk7.repertoire import CATALOG, PSEUDO_INSTRUCTIONS

FONT = "Arial"
HEADER_FILL = PatternFill("solid", fgColor="1F3864")
FORMAT_FILLS = {
    "I": "DDEBF7", "II": "E2EFDA", "III": "FFF2CC", "IV A": "FCE4D6", "IV B": "F8CBAD",
}
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
PRIVILEGE_TEXT = {
    "*": "Yes (*)",
    "**": "Yes (** CPU to IOC)",
    "check": "When ak/af4 = 2X, 6X or 7X",
    "": "No",
}


def _header(ws, headers, widths):
    for col, (title, width) in enumerate(zip(headers, widths), start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font = Font(name=FONT, bold=True, color="FFFFFF")
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        cell.border = BORDER
        ws.column_dimensions[get_column_letter(col)].width = width
    ws.freeze_panes = "C2"
    ws.row_dimensions[1].height = 30


def _body(ws, row, values, fill=None):
    for col, value in enumerate(values, start=1):
        cell = ws.cell(row=row, column=col, value=value)
        cell.font = Font(name=FONT, size=10)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.border = BORDER
        if fill:
            cell.fill = PatternFill("solid", fgColor=fill)


def build(path: Path) -> None:
    wb = Workbook()

    # ------------------------------------------------------------ Instructions
    ws = wb.active
    ws.title = "Instructions"
    headers = ["Code (octal)", "Mnemonic", "Name", "Format", "Category",
               "Card description (May 1971)", "Emulator operation (pseudo-code)",
               "Designators affected", "Privileged", "Repeatable", "Implemented",
               "Notes / assumptions"]
    _header(ws, headers, [13, 10, 30, 8, 15, 48, 48, 16, 18, 11, 12, 48])
    for row, e in enumerate(CATALOG, start=2):
        implemented = e.mnemonic in WORD_HANDLERS or e.mnemonic in HALF_HANDLERS
        _body(ws, row, [
            e.code, e.mnemonic, e.name, e.fmt, e.category, e.card, e.pseudo,
            e.flags or "-", PRIVILEGE_TEXT[e.privileged],
            "Yes" if e.repeatable else "No", "Yes" if implemented else "No",
            e.notes or "",
        ], FORMAT_FILLS.get(e.fmt))
        ws.cell(row=row, column=2).font = Font(name=FONT, size=10, bold=True)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(CATALOG) + 1}"

    # ------------------------------------------------------------ Pseudo instructions
    ws = wb.create_sheet("Pseudo Instructions")
    _header(ws, ["Mnemonic", "Name", "Card description", "Assembles as"], [12, 28, 22, 34])
    for row, (mnemonic, name, card, real) in enumerate(PSEUDO_INSTRUCTIONS, start=2):
        _body(ws, row, [mnemonic, name, card, real])
    ws.freeze_panes = "A2"

    # ------------------------------------------------------------ Formats
    ws = wb.create_sheet("Formats")
    _header(ws, ["Format", "Bit layout", "Notes"], [10, 70, 60])
    formats = [
        ("I", "31-26 f | 25-23 a | 22-20 k | 19-17 b | 16 i | 15-13 s | 12-0 y",
         "k qualifies the operand (Table 4-1). k=0: operand = sy (bits 15-0) + (Bb)."),
        ("II", "31-26 f | 25-23 a | 22-20 f2 | 19-17 b | 16 i | 15-13 s | 12-0 y",
         "Whole-word operand. Card code '01 5' means f=01, f2=5."),
        ("III", "31-26 f | 25-23 a | 22-21 f3 | 20 z | 19-17 b | 16 i | 15-13 s | 12-0 y",
         "Jumps, f=50-53. z must be zero. For f=53 the a field selects the condition."),
        ("IV A", "halfword: 15-10 f | 9-7 a | 6-4 f4 | 3-1 b | 0 i",
         "16-bit; two per word, upper half first (ASR bit 15 tracks which half is next)."),
        ("IV B", "halfword: 15-10 f | 9-7 a | 6-0 m",
         "Shifts. m bit 6 = 0: count = m bits 5-0. m bit 6 = 1: count from Bb (m bit 5 = 0) "
         "or Ab (m bit 5 = 1), b = m bits 3-1."),
        ("Address", "Y = y + (Bb) + (Ss)",
         "Only Bb bits 15-0 index; b=0 = no index. i=1: indirect word, normal (c=10) or "
         "special (c=00); character modes (c=01/11) not implemented."),
        ("Pairs", "(Aa+1, Aa) and (Y+1, Y)",
         "Aa+1 / Y+1 taken as the most-significant word, from the card's notation order."),
        ("ASR", "bit 15 upper/lower | 14-12 class I-III lockout | 11-9 mode | 8 load base enable "
         "| 3 OD | 2 CD equal | 1 CD >= | 0 CD outside", "Card page 5."),
    ]
    for row, values in enumerate(formats, start=2):
        _body(ws, row, list(values))
    ws.freeze_panes = "A2"

    # ------------------------------------------------------------ Notation
    ws = wb.create_sheet("Notation")
    _header(ws, ["Symbol", "Meaning"], [16, 90])
    notation = [
        ("Y", "Operand: k-qualified for Format I, whole word otherwise"),
        ("Yaddr", "Operand address y + (Bb) + (Ss), after any indirect addressing"),
        ("Aa, A+1", "Accumulator a and accumulator a+1 (A7+1 wraps to A0)"),
        ("{X:Z}", "64-bit pair, X the most-significant word"),
        ("A'", "Ones' complement (bitwise NOT)"),
        ("&  |  ^", "Logical AND, inclusive OR, exclusive OR"),
        ("+  -", "32-bit ones' complement add / subtract on a subtractive adder: x - x = +0; "
                  "-0 results only from (-0) + (-0) (assumed UNIVAC practice)"),
        ("CD", "Compare designator, ASR bits 2-0 (equal, greater-or-equal, outside limits)"),
        ("OD", "Fixed point overflow designator, ASR bit 3"),
        ("ak, af4", "a and k (or a and f4) concatenated: bit number or CMR address"),
        ("CMR", "Control memory: 00-07 A, 11-17 B1-7, 20-27 S0-7, 6x breakpoint, 7x ASR "
                "(task); +100 for the interrupt set; 110 monitor clock, 140-157 ICW/DSW, "
                "160-167 SPR, 170-177 SIR"),
        ("(.)  (+)  (-)", "Card symbols for logical product, logical sum, logical difference"),
        ("Source", "AN/UYK-7 Repertoire of Instructions card, May 1971 (REV 5.71), pages 1-6; "
                   "Principles of Operation Table 4-1 (k designator interpretation)"),
    ]
    for row, values in enumerate(notation, start=2):
        _body(ws, row, list(values))
    ws.freeze_panes = "A2"

    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "docs" / "AN_UYK-7_Instruction_Table.xlsx"
    build(out)
    print(f"wrote {len(CATALOG)} instructions to {out}")


if __name__ == "__main__":
    main()
