"""Command-line entry point."""

import argparse

from .cpu import CPU, IllegalInstruction


def _parse_deposit(text: str) -> tuple[int, int]:
    try:
        addr, word = text.split(":")
        return int(addr, 8), int(word, 8)
    except ValueError:
        raise argparse.ArgumentTypeError("expected ADDR:WORD in octal, e.g. 0:4000000005")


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
    args = parser.parse_args(argv)

    if args.gui:
        from .gui import main as gui_main

        gui_main(blank=args.blank, deposits=args.deposit)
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
