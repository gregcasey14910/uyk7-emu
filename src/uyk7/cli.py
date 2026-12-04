"""Command-line entry point."""

import argparse

from .cpu import CPU, IllegalInstruction


def _parse_deposit(text: str) -> tuple[int, int]:
    try:
        addr, word = text.split(":")
        return int(addr, 8), int(word, 8)
    except ValueError:
        raise argparse.ArgumentTypeError("expected ADDR:WORD in octal, e.g. 0:4000000005")


def _parse_reg(text: str) -> tuple[str, int, int]:
    try:
        name, value = text.split(":")
        bank, index = name[0].upper(), int(name[1:])
        if bank not in "ABS" or not 0 <= index < 8:
            raise ValueError
        return bank, index, int(value, 8)
    except ValueError:
        raise argparse.ArgumentTypeError("expected REG:VALUE, REG in A0-A7/B0-B7/S0-S7, VALUE octal")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="uyk7", description="AN/UYK-7 CPU emulator")
    parser.add_argument("--gui", action="store_true", help="open the CPU register visualization")
    parser.add_argument("--steps", type=int, default=None, help="maximum instructions to run")
    parser.add_argument("--start", type=lambda s: int(s, 8), default=0, help="start address (octal)")
    parser.add_argument("--blank", action="store_true",
                        help="GUI: start with memory and all registers cleared")
    parser.add_argument("--deposit", action="append", default=[], metavar="ADDR:WORD",
                        type=_parse_deposit,
                        help="GUI: write octal WORD at octal ADDR (repeatable; implies --blank)")
    parser.add_argument("--reg", action="append", default=[], metavar="REG:VALUE",
                        type=_parse_reg,
                        help="GUI: preset task register, e.g. B1:10 or S2:200 (octal; repeatable)")
    parser.add_argument("--basic", metavar="FILE",
                        help="GUI: open a BASIC program and compile it into memory at 0")
    parser.add_argument("--panel", action="store_true",
                        help="GUI: also open the maintenance panel window")
    parser.add_argument("--cyd", action="store_true",
                        help="GUI: mirror the maintenance panel to the toy's CYD screens over Wi-Fi (UDP 47070/47071)")
    args = parser.parse_args(argv)

    if args.gui:
        from .gui import main as gui_main

        gui_main(blank=args.blank, deposits=args.deposit, regs=args.reg,
                 basic_file=args.basic, panel=args.panel, cyd=args.cyd)
        return 0

    cpu = CPU()
    cpu.reset(args.start)
    try:
        n = cpu.run(args.steps)
    except IllegalInstruction as e:
        print(f"halted: {e}")
        return 1
    print(f"ran {n} instructions, P={cpu.regs.p:o}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
