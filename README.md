# uyk7-emu

A Python emulator of the **AN/UYK-7** CPU section.

## Status

Scaffold only. The memory model, CPU fetch/decode/execute loop and the
instruction dispatch table are in place. Instruction semantics will be filled
in from the architecture and ISA reference collected in [docs/](docs/).

## Layout

```
src/uyk7/
  word.py     32-bit word helpers (ones' complement arithmetic)
  memory.py   main memory
  cpu.py      registers, fetch/decode/execute loop
  isa.py      instruction formats and opcode dispatch table
  cli.py      command-line entry point
tests/        pytest suite
docs/         architecture and ISA notes
```

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest
```

## Run

```powershell
uyk7 --help
```
