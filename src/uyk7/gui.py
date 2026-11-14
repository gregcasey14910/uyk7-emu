"""Tkinter CPU register visualization for the AN/UYK-7 emulator."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .cpu import CPU, IllegalInstruction
from .isa import ADDRESS_MASK, FORMAT_I_MNEMONICS, decode, disassemble, encode_format_i
from .word import lower

K_DESCRIPTIONS = {
    1: "Y 15-0, sign extended",
    2: "Y 31-16, sign extended",
    3: "Y 31-0, whole word",
    4: "Y 7-0, zero extended",
    5: "Y 15-8, zero extended",
    6: "Y 23-16, zero extended",
    7: "Y 31-24, zero extended",
}
from .memory import Memory, MemoryError_


class CPUWindow:
    def __init__(
        self,
        root: tk.Tk,
        cpu: CPU | None = None,
        blank: bool = False,
        deposits: list[tuple[int, int]] | None = None,
    ) -> None:
        self.root = root
        self.cpu = cpu or CPU(Memory(256))
        self.status_label: ttk.Label
        self.program_counter_label: ttk.Label
        self.cycle_label: ttk.Label
        self.accumulator_labels: list[ttk.Label] = []
        self.index_labels: list[ttk.Label] = []
        self.task_a_labels: list[ttk.Label] = []
        self.task_b_labels: list[ttk.Label] = []
        self.task_s_labels: list[ttk.Label] = []
        self.interrupt_a_labels: list[ttk.Label] = []
        self.interrupt_b_labels: list[ttk.Label] = []
        self.interrupt_s_labels: list[ttk.Label] = []
        self.mode_label: ttk.Label
        self.task_panel: ttk.LabelFrame
        self.interrupt_panel: ttk.LabelFrame
        self.memory_tree: ttk.Treeview
        self.asr_label: ttk.Label
        self.y_label: ttk.Label
        self.demo_instruction_count = 0
        self.last_instruction_word: int = 0

        root.title("AN/UYK-7 CPU Registers")
        root.minsize(1400, 720)

        self._build_layout()
        if blank or deposits:
            self.clear_all()
            for address, word in deposits or []:
                self.cpu.mem.write(address, word)
            self.refresh()
        else:
            self.load_demo()

    def _build_layout(self) -> None:
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(main)
        header.pack(fill=tk.X, pady=(0, 10))

        ttk.Label(header, text="AN/UYK-7 CPU", font=("TkDefaultFont", 16, "bold")).pack(
            side=tk.LEFT
        )
        self.status_label = ttk.Label(header, text="Running", font=("TkDefaultFont", 11))
        self.status_label.pack(side=tk.RIGHT)

        controls = ttk.Frame(main)
        controls.pack(fill=tk.X, pady=(0, 10))
        ttk.Button(controls, text="Step", command=self.step).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(controls, text="Run", command=self.run).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(controls, text="Reset + Load Demo", command=self.load_demo).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(controls, text="Clear", command=self.clear_all).pack(
            side=tk.LEFT, padx=(0, 18)
        )
        ttk.Label(controls, text="Addr (octal):").pack(side=tk.LEFT)
        self.deposit_addr = tk.StringVar(value="0")
        ttk.Entry(controls, textvariable=self.deposit_addr, width=8, font=("Consolas", 10)).pack(
            side=tk.LEFT, padx=(4, 8)
        )
        ttk.Label(controls, text="Word (octal):").pack(side=tk.LEFT)
        self.deposit_word = tk.StringVar(value="00000000000")
        ttk.Entry(controls, textvariable=self.deposit_word, width=13, font=("Consolas", 10)).pack(
            side=tk.LEFT, padx=(4, 6)
        )
        ttk.Button(controls, text="Deposit", command=self.deposit).pack(side=tk.LEFT)

        state = ttk.LabelFrame(main, text="Processor State", padding=8)
        state.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(state, text="Program Counter (P):").grid(row=0, column=0, sticky=tk.W)
        self.program_counter_label = ttk.Label(state, text="000000")
        self.program_counter_label.grid(row=0, column=1, sticky=tk.W, padx=(8, 30))
        ttk.Label(state, text="Cycles:").grid(row=0, column=2, sticky=tk.W)
        self.cycle_label = ttk.Label(state, text="0")
        self.cycle_label.grid(row=0, column=3, sticky=tk.W, padx=8)
        ttk.Label(state, text="Mode:").grid(row=0, column=4, sticky=tk.W)
        self.mode_label = ttk.Label(state, text="TASK")
        self.mode_label.grid(row=0, column=5, sticky=tk.W, padx=8)
        ttk.Button(state, text="Task", command=lambda: self.switch_mode("task")).grid(
            row=0, column=6, padx=(20, 4)
        )
        ttk.Button(
            state, text="Interrupt", command=lambda: self.switch_mode("interrupt")
        ).grid(row=0, column=7, padx=4)
        ttk.Label(state, text="ASR:").grid(row=1, column=0, sticky=tk.W, pady=(6, 0))
        self.asr_label = ttk.Label(state, text="00000000000")
        self.asr_label.grid(row=1, column=1, sticky=tk.W, padx=(8, 30), pady=(6, 0))
        ttk.Label(state, text="Effective Y:").grid(row=2, column=0, sticky=tk.W, pady=(4, 0))
        self.y_label = ttk.Label(state, text="Y = 000000; B = 0000000; S = 0000000; EA = 00000000000")
        self.y_label.grid(row=2, column=1, columnspan=7, sticky=tk.W, padx=(8, 0), pady=(4, 0))

        registers = ttk.Frame(main)
        registers.pack(fill=tk.BOTH, expand=True)
        registers.grid_columnconfigure(0, weight=1)
        registers.grid_columnconfigure(1, weight=1)
        registers.grid_columnconfigure(2, weight=1)
        registers.grid_rowconfigure(0, weight=1)

        task_panel = ttk.LabelFrame(registers, text="Task Mode", padding=8)
        task_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        self.task_panel = task_panel
        memory_panel = ttk.LabelFrame(registers, text="Memory Around P", padding=8)
        memory_panel.grid(row=0, column=1, sticky="nsew", padx=3)
        interrupt_panel = ttk.LabelFrame(registers, text="Interrupt Mode", padding=8)
        interrupt_panel.grid(row=0, column=2, sticky="nsew", padx=(3, 0))
        self.interrupt_panel = interrupt_panel

        self.memory_tree = ttk.Treeview(
            memory_panel,
            columns=("pointer", "address", "word_octal", "word_hex", "assembly"),
            show="headings",
            height=30,
        )
        self.memory_tree.heading("pointer", text="")
        self.memory_tree.heading("address", text="Address (octal)")
        self.memory_tree.heading("word_octal", text="Word (octal)")
        self.memory_tree.heading("word_hex", text="Word (hex)")
        self.memory_tree.heading("assembly", text="Disassembly")
        self.memory_tree.column("pointer", width=25, minwidth=25, anchor=tk.CENTER)
        self.memory_tree.column("address", width=85, minwidth=85, anchor=tk.E)
        self.memory_tree.column("word_octal", width=105, minwidth=105, anchor=tk.E)
        self.memory_tree.column("word_hex", width=100, minwidth=100, anchor=tk.E)
        self.memory_tree.column("assembly", width=180, minwidth=180, anchor=tk.W)
        self.memory_tree.pack(fill=tk.BOTH, expand=True)

        task_a = ttk.LabelFrame(task_panel, text="Accumulator A0-A7", padding=4)
        task_a.pack(fill=tk.X)
        task_b = ttk.LabelFrame(task_panel, text="Index B0-B7", padding=4)
        task_b.pack(fill=tk.X)
        task_s = ttk.LabelFrame(task_panel, text="Base S0-S7", padding=4)
        task_s.pack(fill=tk.X)
        interrupt_a = ttk.LabelFrame(interrupt_panel, text="Accumulator A0-A7", padding=4)
        interrupt_a.pack(fill=tk.X)
        interrupt_b = ttk.LabelFrame(interrupt_panel, text="Index B0-B7", padding=4)
        interrupt_b.pack(fill=tk.X)
        interrupt_s = ttk.LabelFrame(interrupt_panel, text="Base S0-S7", padding=4)
        interrupt_s.pack(fill=tk.X)

        self.task_a_labels = self._add_register_bank(task_a, "A", 32)
        self.task_b_labels = self._add_register_bank(task_b, "B", 19)
        self.task_s_labels = self._add_register_bank(task_s, "S", 19)
        self.interrupt_a_labels = self._add_register_bank(interrupt_a, "A", 32)
        self.interrupt_b_labels = self._add_register_bank(interrupt_b, "B", 19)
        self.interrupt_s_labels = self._add_register_bank(interrupt_s, "S", 19)
        self.accumulator_labels = self.task_a_labels
        self.index_labels = self.task_b_labels
        self.refresh()

    def _add_register_bank(
        self, parent: ttk.LabelFrame, prefix: str, bits_wide: int
    ) -> list[ttk.Label]:
        labels: list[ttk.Label] = []
        octal_width = (bits_wide + 2) // 3
        for index in range(8):
            row = index % 8
            column = index // 8
            panel = ttk.Frame(parent)
            panel.grid(row=row, column=column, sticky=tk.W, padx=6, pady=3)
            ttk.Label(panel, text=f"{prefix}{index}", width=7).pack(side=tk.LEFT)
            value_label = ttk.Label(
                panel,
                text="0" * octal_width,
                font=("Consolas", 10),
                width=octal_width,
            )
            value_label.pack(side=tk.LEFT)
            labels.append(value_label)
        return labels

    def load_demo(self) -> None:
        """Load a short Format I program exercising the k designators."""
        self.cpu = CPU(Memory(256))
        program = [
            encode_format_i(0o10, a=0, k=0, y=5),          # LA  A0, =5
            encode_format_i(0o10, a=1, k=3, y=0o50),       # LA  A1, 50 k3 (whole word)
            encode_format_i(0o10, a=2, k=1, y=0o50),       # LA  A2, 50 k1 (lower half, SE)
            encode_format_i(0o10, a=3, k=2, y=0o50),       # LA  A3, 50 k2 (upper half, SE)
            encode_format_i(0o10, a=4, k=7, y=0o50),       # LA  A4, 50 k7 (top byte, ZE)
            encode_format_i(0o14, a=0, k=0, y=3),          # AA  A0, =3
            encode_format_i(0o15, a=0, k=3, y=0o51),       # LSUM A0, 51 k3 -> A1
            encode_format_i(0o20, a=1, k=0, y=2),          # LB  B1, =2
            encode_format_i(0o10, a=5, k=3, b=1, y=0o50),  # LA  A5, 50,B1 k3 (addr 52)
            encode_format_i(0o24, a=0, k=3, y=0o60),       # SA  A0, 60 k3
            encode_format_i(0o24, a=4, k=5, y=0o60),       # SA  A4, 60 k5 (byte 15-8)
            encode_format_i(0o35, a=6, k=3, y=0o61),       # RI  A6, 61 k3
            encode_format_i(0o44, a=0, k=0, y=8),          # C   A0, =10
        ]
        self.cpu.mem.load(program, 0)
        self.cpu.mem.load([0x1234_8765, 0x0000_0010, 0xFFFF_FFF0], 0o50)
        self.cpu.mem.write(0o61, 41)
        self.cpu.reset()
        self.last_instruction_word = 0
        self.demo_instruction_count = len(program)
        self.refresh()

    def clear_all(self) -> None:
        """Zero all memory and every register (both modes), P=0."""
        self.cpu = CPU(Memory(self.cpu.mem.size))
        self.cpu.reset()
        self.last_instruction_word = 0
        self.demo_instruction_count = 0
        self.refresh()

    def deposit(self) -> None:
        """Write one octal word into memory, like a maintenance-panel deposit."""
        try:
            address = int(self.deposit_addr.get(), 8)
            word = int(self.deposit_word.get(), 8)
            self.cpu.mem.write(address, word)
        except (ValueError, MemoryError_) as error:
            self.status_label.configure(text=f"Deposit failed: {error}")
            return
        self.deposit_addr.set(f"{address + 1:o}")
        self.refresh()

    def switch_mode(self, mode: str) -> None:
        self.cpu.switch_mode(mode)
        self.refresh()

    def refresh(self) -> None:
        banks = (
            (self.cpu.task_regs.a, self.task_a_labels, 32),
            (self.cpu.task_regs.b, self.task_b_labels, 19),
            (self.cpu.task_regs.s, self.task_s_labels, 19),
            (self.cpu.interrupt_regs.a, self.interrupt_a_labels, 32),
            (self.cpu.interrupt_regs.b, self.interrupt_b_labels, 19),
            (self.cpu.interrupt_regs.s, self.interrupt_s_labels, 19),
        )
        for values, labels, bits_wide in banks:
            for index, label in enumerate(labels):
                label.configure(text=self._format_octal(values[index], bits_wide))

        self.program_counter_label.configure(text=f"{self.cpu.regs.p:06o}")
        self.cycle_label.configure(text=str(self.cpu.cycles))
        self.mode_label.configure(text=self.cpu.mode.upper())
        self.asr_label.configure(text=self._format_octal(self.cpu.asr, 32))
        self._refresh_y_calculation()
        self.task_panel.configure(
            text="Task Mode - ACTIVE" if self.cpu.mode == "task" else "Task Mode"
        )
        self.interrupt_panel.configure(
            text="Interrupt Mode - ACTIVE"
            if self.cpu.mode == "interrupt"
            else "Interrupt Mode"
        )
        if self.cpu.halted:
            self.status_label.configure(text="Halted")
        elif self.demo_instruction_count and self.cpu.cycles >= self.demo_instruction_count:
            self.status_label.configure(text="Demo Complete")
        else:
            self.status_label.configure(text="Running")
        self._refresh_memory()

    @staticmethod
    def _format_octal(value: int, bits_wide: int) -> str:
        mask = (1 << bits_wide) - 1
        octal_width = (bits_wide + 2) // 3
        return f"{value & mask:0{octal_width}o}"

    def _refresh_y_calculation(self) -> None:
        inst = decode(self.last_instruction_word)
        if inst.f < 0o10 or not FORMAT_I_MNEMONICS.get(inst.f):
            self.y_label.configure(text="(last instruction is not Format I)")
            return
        b_value = lower(self.cpu.regs.b[inst.b]) if inst.b else 0
        if inst.k == 0:
            text = (
                f"k=0 constant: sy={inst.sy:06o} + B{inst.b}={b_value:06o} "
                f"=> operand (16-bit, sign extended)"
            )
        else:
            s_value = self.cpu.regs.s[inst.s] & ADDRESS_MASK
            effective = (inst.y + b_value + s_value) & ADDRESS_MASK
            text = (
                f"k={inst.k}  y={inst.y:05o} + B{inst.b}={b_value:06o} + "
                f"S{inst.s}={s_value:06o} => Y={effective:06o}  [{K_DESCRIPTIONS[inst.k]}]"
            )
            if inst.i:
                text += "  (indirect: not implemented)"
        self.y_label.configure(text=text)

    def _refresh_memory(self) -> None:
        for item in self.memory_tree.get_children():
            self.memory_tree.delete(item)

        center = self.cpu.regs.p
        first = max(0, center - 15)
        last = min(self.cpu.mem.size, first + 30)
        first = max(0, last - 30)

        for address in range(first, last):
            word = self.cpu.mem.read(address)
            pointer = ">" if address == self.cpu.regs.p else ""
            item = self.memory_tree.insert(
                "",
                tk.END,
                values=(
                    pointer,
                    f"{address:06o}",
                    f"{word:011o}",
                    f"0x{word:08X}",
                    disassemble(word),
                ),
            )
            if address == self.cpu.regs.p:
                self.memory_tree.selection_set(item)
                self.memory_tree.see(item)

    def step(self) -> None:
        if self.demo_instruction_count and self.cpu.cycles >= self.demo_instruction_count:
            self.status_label.configure(text="Demo Complete")
            return
        if self.cpu.halted:
            return
        try:
            address = self.cpu.regs.p
            self.last_instruction_word = self.cpu.mem.read(address) & 0xFFFFFFFF
            self.cpu.step()
        except IllegalInstruction as error:
            self.status_label.configure(text=f"Halted: {error}")
        self.refresh()

    def run(self) -> None:
        if self.demo_instruction_count:
            remaining = self.demo_instruction_count - self.cpu.cycles
            if remaining <= 0:
                self.status_label.configure(text="Demo Complete")
                return
        try:
            self.cpu.run(
                max_steps=remaining if self.demo_instruction_count else 20
            )
        except IllegalInstruction as error:
            self.status_label.configure(text=f"Halted: {error}")
        self.refresh()


def main(blank: bool = False, deposits: list[tuple[int, int]] | None = None) -> None:
    root = tk.Tk()
    CPUWindow(root, blank=blank, deposits=deposits)
    root.mainloop()


if __name__ == "__main__":
    main()
