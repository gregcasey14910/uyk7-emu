"""Tkinter CPU register visualization for the AN/UYK-7 emulator."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from .cpu import CPU, IllegalInstruction
from .isa import decode, disassemble, encode_format_i
from .memory import Memory


class CPUWindow:
    def __init__(self, root: tk.Tk, cpu: CPU | None = None) -> None:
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

        task_a = ttk.LabelFrame(task_panel, text="Accumulator A0-A15", padding=4)
        task_a.pack(fill=tk.X)
        task_b = ttk.LabelFrame(task_panel, text="Index B0-B15", padding=4)
        task_b.pack(fill=tk.X)
        task_s = ttk.LabelFrame(task_panel, text="Base S0-S15", padding=4)
        task_s.pack(fill=tk.X)
        interrupt_a = ttk.LabelFrame(interrupt_panel, text="Accumulator A0-A15", padding=4)
        interrupt_a.pack(fill=tk.X)
        interrupt_b = ttk.LabelFrame(interrupt_panel, text="Index B0-B15", padding=4)
        interrupt_b.pack(fill=tk.X)
        interrupt_s = ttk.LabelFrame(interrupt_panel, text="Base S0-S15", padding=4)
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
        for index in range(16):
            row = index % 8
            column = index // 8
            panel = ttk.Frame(parent)
            panel.grid(row=row, column=column, sticky=tk.W, padx=6, pady=3)
            ttk.Label(panel, text=f"{prefix}{index:02d}", width=7).pack(side=tk.LEFT)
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
        self.cpu = CPU(Memory(256))
        opcodes = [
            0o10, 0o11, 0o12, 0o13, 0o14, 0o15, 0o16, 0o17,
            0o20, 0o22, 0o23, 0o24, 0o25, 0o26, 0o27,
            0o30, 0o31, 0o32, 0o33, 0o34, 0o35, 0o36,
        ]
        demo_words = [opcodes[index % len(opcodes)] for index in range(55)]
        for address, opcode in enumerate(demo_words):
            operand = 40 + (address % 12)
            a = 3 + (address % 8)
            b = 5 if opcode == 0o11 else 0
            target = operand
            if opcode == 0o22:
                target = min(address + 1, 54)
            elif opcode == 0o23:
                target = address & 0x7F
            self.cpu.mem.write(
                address,
                encode_format_i(opcode, a=a, b=b, y=target),
            )
        for address, value in enumerate(
            (0x1234_5678, 0x0000_0005, 0x0000_0003, 0x0000_0002,
             0x00FF_00FF, 0xAAAA_5555, 0x0F0F_F0F0, 0x5555_AAAA,
             0x0000_001F, 0x8000_0000, 0x7FFF_FFFF, 0xFFFFFFFF),
            start=40,
        ):
            self.cpu.mem.write(address, value)
        self.cpu.reset()
        self.last_instruction_word = 0
        self.demo_instruction_count = 55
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
        y_value = inst.y & ((1 << 18) - 1)
        if inst.i:
            b_value = self.cpu.regs.b[inst.b & 0xF]
            s_value = self.cpu.regs.s[inst.s & 0xF]
            effective = (y_value + b_value + s_value) & ((1 << 32) - 1)
            text = (
                f"Y={self._format_octal(y_value, 18)} + "
                f"B{inst.b & 0xF:02d}={self._format_octal(b_value, 19)} + "
                f"S{inst.s & 0xF:02d}={self._format_octal(s_value, 19)} "
                f"=> EA={self._format_octal(effective, 32)}"
            )
        else:
            text = (
                f"Y={self._format_octal(y_value, 18)} (direct) "
                f"=> EA={self._format_octal(y_value, 18)}"
            )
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


def main() -> None:
    root = tk.Tk()
    CPUWindow(root)
    root.mainloop()


if __name__ == "__main__":
    main()
