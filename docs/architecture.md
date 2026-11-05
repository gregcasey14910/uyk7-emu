# AN/UYK-7 CPU architecture notes

Collected from `Scanned_20261105-0914.pdf`. Some values and names below are based
on OCR and should be checked against the original scanned pages before emulator
implementation details are considered final.

Reference source for the instruction repertoire:

- Source: [UNIVAC AN/UYK-7 Repertoire of Instructions, 6 pages, May 1971](https://vipclubmn.org/CodeCards/AN_UYK-7%20Repertoire%20of%20Instructions%20(6%20page,%20May%201971).PDF)
- [AN/UYK-7 Repertoire of Instructions, May 1971 (PDF)](AN_UYK-7_Repertoire_of_Instructions_May_1971.pdf)
- [Instruction card page 1](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_1.png)
- [Instruction card page 2](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_2.png)
- [Instruction card page 3](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_3.png)
- [Instruction card page 4](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_4.png)
- [Instruction card page 5](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_5.png)
- [Instruction card page 6](AN_UYK-7_Repertoire_of_Instructions_May_1971_page_6.png)

## System overview

The AN/UYK-7 is a general-purpose digital computer with multiprocessing support.
Its nominal configuration can contain:

- Up to three central processors (CPs), operating independently
- Up to 16 memory units
- Up to four I/O controllers per CP
- 4, 8, 12, or 16 I/O channels per I/O controller

Communication uses separate daisy-chained bus systems:

- Instruction bus
- Operand bus
- I/O bus

Each CP interfaces with memory through instruction and operand buses and with
an I/O controller through an operand bus. Each I/O controller communicates with
memory through the I/O bus.

The basic processor characteristics are:

- Central processor cycle time: 750 ns
- Main-memory read/write cycle time: 1.5 us
- Instruction repertoire: 131 instructions
- Privileged instructions: 16
- Processor control memory: 82 words
- NDRO memory: 512 32-bit words

## Word and data formats

- Program words are 32 bits.
- Data-word values use ones' complement representation.
- Two representations of zero exist: positive zero and negative zero; they are
  equivalent for zero testing.
- The emulator currently stores words as unsigned Python integers in the range
  `0..0xffffffff`.

## Registers

The central processor has the following addressable register groups:

| Register group | Count | Purpose |
|---|---:|---|
| Accumulators | 16 | Arithmetic and logical data |
| Base registers | 16 | Base-addressing information |
| Index registers | 14 | Indexed addressing information |
| Segment-identification registers | 8 | Segment identification |
| Storage-protection registers | 8 | Memory protection |
| Designator storage words | 12 | Processor storage/control information |
| Initial-condition words | 4 | Processor initial conditions |
| Processor status | 1 | Current processor/control status |
| Monitor-clock register | 1 | Processor timing/monitoring |
| Breakpoint register | 1 | Execution breakpoint support |
| Active status register | 1 | Active processor status |

The processor control memory contains variable-width register-addressing
storage words, reportedly 16 through 23 bits and 32 bits depending on address.
These widths must be verified against the detailed chapters before modeling
the control memory.

## Memory and addressing

Each memory unit contains 16,384 32-bit words. The basic documented maximum is
16 memory units per CP; the expanded addressing figure reaches 262,144 words.

Operands support direct and indirect addressing. Memory protection covers:

- Read access
- Write access
- Indirect addressing
- Instruction execution

The maximum lock-in capability uses variable-size segments up to 65K words, with
segment size adjustable in one-word increments. Exact protection-key and segment
encoding must be confirmed from the detailed reference sections.

There are two principal memory classifications in the processor description:

- DRO memory: normal central processor memory loaded for operation
- NDRO memory: permanent read-only memory used for:
  - Hardware fault analysis
  - Load-failure analysis
  - Automatic recovery
  - Bootstrap programs
  - Auto-start handling

NDRO memory contents are site-specific and require the associated site
Specification SB-12062/xx.

## Instruction formats

TODO: replace this section after extracting and verifying the detailed
instruction-format diagrams and field definitions from the manual.

The PDF introduction lists instructions by octal opcode and execution time, but
does not provide enough page-level detail here for a complete emulator format
definition.

## Instruction set

| Opcode (octal) | Mnemonic | Description | Implemented |
|---|---|---|---|
| 000 | Illegal | Illegal instruction | Emulator performs illegal-instruction handling |
| 010 | LA | Load memory operand Y into accumulator A | Yes |
| 011 | LXB | Load memory operand Y into accumulator A and increment index/base register B | Yes |
| 012 | LDIF | Load ones-complement difference Y - (A_a) into A_(a+1); preserve A_a | Yes |
| 013 | ANA | Subtract memory operand Y from accumulator A_a; store in A_a | Yes |

The complete repertoire is an implementation target. The emulator must not treat
the introductory opcode table as authoritative until all OCR errors are checked
against the original pages.

## Interrupts and states

The introduction identifies the following Class I interrupt sources:

| Interrupt | Source unit |
|---|---|
| Operand memory resume | Central processor |
| Instruction-memory resume | Central processor |
| IOC command resume | Central processor |
| IOC interrupt-code resume | Central processor |
| Memory resume | I/O controller |
| Intercomputer timeout | I/O controller |
| Power tolerance | Power supply |

Control can come from three sources:

- Operator panel for normal on-line operation
- Maintenance console for optional off-line maintenance
- Remote console for optional remote monitoring/control

The operator, maintenance, and remote consoles are optional relative to basic
system operation.
