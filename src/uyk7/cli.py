"""Command-line entry point."""

import argparse

from .cpu import CPU, IllegalInstruction


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="uyk7", description="AN/UYK-7 CPU emulator")
    parser.add_argument("--gui", action="store_true", help="open the CPU register visualization")
    parser.add_argument("--steps", type=int, default=None, help="maximum instructions to run")
    parser.add_argument("--start", type=lambda s: int(s, 8), default=0, help="start address (octal)")
    args = parser.parse_args(argv)

    if args.gui:
        from .gui import main as gui_main

        gui_main()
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
