"""Tkinter CPU register visualization for the AN/UYK-7 emulator."""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, ttk

from .basic import BasicError, CompiledProgram, compile_basic, read_string
from .cpu import CPU, RESTARTABLE, IllegalInstruction
from .isa import ADDRESS_MASK, decode, disassemble, encode_format_i, is_half_opcode, lookup
from .memory import Memory, MemoryError_
from .widgets import Led, ToggleSwitch
from .word import lower, to_int

GUI_MEMORY_WORDS = 1 << 13   # the full reach of the 13-bit y field
MEMORY_ROWS = 30
BASIC_STEP_LIMIT = 100_000
RUN_SLICE_MS = 30          # a run executes in slices this long, so the windows stay live
# Correlation colours: BASIC line <-> the memory words it generated.
LINE_COLORS = ("#ffd6d6", "#ffe7c2", "#fff6a8", "#d6f5c6",
               "#c8eef2", "#d2dcfc", "#e5d3fa", "#f8d0e8")

SAMPLE_BASIC = """10 REM Sum 1..10 into S; squares go to the output
20 S = 0
30 FOR I = 1 TO 10
40 S = S + I
50 PRINT I * I
60 NEXT I
70 AReg0 = S
80 IF S > 50 THEN AReg1 = (S - 5) / 2
90 PRINT "SUM = "; S
100 END
"""

K_DESCRIPTIONS = {
    1: "Y 15-0, sign extended",
    2: "Y 31-16, sign extended",
    3: "Y 31-0, whole word",
    4: "Y 7-0, zero extended",
    5: "Y 15-8, zero extended",
    6: "Y 23-16, zero extended",
    7: "Y 31-24, zero extended",
}

JUMP_SWITCHES = (1, 2, 3)   # JC / RJC, a = 1-3: toggles only
HALT_LIGHT = 4              # HALT is the card's "4-Stop": light only
STOP_SWITCHES = (5, 6, 7)   # JSC / RJSC, a = 5-7: toggle and light


class CPUWindow:
    def __init__(
        self,
        root: tk.Tk,
        cpu: CPU | None = None,
        blank: bool = False,
        deposits: list[tuple[int, int]] | None = None,
        regs: list[tuple[str, int, int]] | None = None,
        basic_file: str | None = None,
        panel: bool = False,
        cyd: bool = False,
    ) -> None:
        self.root = root
        self.cpu = cpu or CPU(Memory(GUI_MEMORY_WORDS))
        self.switches: set[int] = set()  # console switch settings survive Clear / Reset
        self.cpu.switches = self.switches
        self.switch_widgets: dict[int, ToggleSwitch] = {}
        self.leds: dict[int, Led] = {}
        self.basic_program: CompiledProgram | None = None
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
        self.running = False              # a run is in progress (see _run_slice)
        self.run_basic = False            # ... started by Run BASIC
        self.stop_requested = False
        self.stop_at_line = False         # STOP in a BASIC mode: finish the line first
        self.status_note = "Ready"        # status shown while not running
        self.line_starts: set[int] = set()  # addresses where BASIC lines begin
        self.line_instruction_count = 0   # UYK-7 instructions so far in this BASIC line
        self._run_job: str | None = None

        root.title("AN/UYK-7 CPU Registers")
        root.minsize(1500, 720)

        self._build_layout()
        if blank or deposits or regs:
            self.clear_all()
            for address, word in deposits or []:
                self.cpu.mem.write(address, word)
            for bank, index, value in regs or []:
                self.set_register(bank, index, value)
            self.refresh()
        else:
            self.load_demo()
        if basic_file:
            self.basic_open(basic_file)
        if panel:
            self.open_panel()
        if cyd:
            self.start_cyd_link()

    def start_cyd_link(self) -> None:
        """Mirror the maintenance panel onto the toy's CYD screens (UDP, see uyk7.link).
        The link needs the panel's widgets, so it keeps a hidden panel when none is open."""
        from .link import PanelLink

        def panel_for_link():
            existing = getattr(self, "panel", None)
            if existing is None or not existing.winfo_exists():
                self.open_panel(show=False)
            return self.panel

        self.cyd_link = PanelLink(self.root, panel_for_link)

    def open_panel(self, show: bool = True) -> None:
        """Open (or bring forward) the maintenance panel window; show=False builds it
        hidden (the CYD link uses it while the window is closed)."""
        from .panel import open_panel

        existing = getattr(self, "panel", None)
        if existing is not None and existing.winfo_exists():
            if show:
                existing.bring_to_front()
            return
        actions = {("BASIC", "RUN"): self.basic_run, ("BASIC", "STEP"): self.basic_step,
                   ("UYK-7", "RUN"): self.run, ("UYK-7", "STEP"): self.step,
                   "STOP": self.request_stop, "MASTER CLEAR": self.master_clear,
                   "LINE COUNT": lambda: self.line_instruction_count,
                   "RUNNING": lambda: self.running}
        self.panel = open_panel(self.root, lambda: self.cpu, on_change=self.refresh,
                                actions=actions)
        if not show:
            self.panel.withdraw()
            return
        # once both windows have been drawn, lay them out side by side
        self.root.after(400, self._place_side_by_side)

    def _place_side_by_side(self) -> None:
        """Put the panel at the left of the screen and the main window at the right,
        narrowing the main window (down to its minimum width) so they don't overlap."""
        panel = getattr(self, "panel", None)
        if panel is None or not panel.winfo_exists():
            return
        root = self.root
        root.update_idletasks()
        gap, top = 12, 72                 # room for window borders, title bar and taskbar
        screen_w = root.winfo_screenwidth()
        panel_w, panel_h = panel.winfo_width(), panel.winfo_height()
        main_w, main_h = root.winfo_width(), root.winfo_height()
        min_w = root.minsize()[0]
        room = screen_w - panel_w - gap
        if main_w > room:
            main_w = max(room, min_w)     # still overlaps if the screen is too narrow
        panel.geometry(f"{panel_w}x{panel_h}+0+{top}")
        root.geometry(f"{main_w}x{main_h}+{max(screen_w - main_w, 0)}+{top}")
        panel.bring_to_front()

    def _build_layout(self) -> None:
        panes = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        panes.pack(fill=tk.BOTH, expand=True)
        main = ttk.Frame(panes, padding=12)
        panes.add(main, weight=4)
        panes.add(self._build_basic_panel(panes), weight=1)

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
        ttk.Button(controls, text="Stop", command=lambda: self.request_stop(False)).pack(
            side=tk.LEFT, padx=(0, 6))
        ttk.Button(controls, text="Reset + Load Demo", command=self.load_demo).pack(
            side=tk.LEFT, padx=(0, 6)
        )
        ttk.Button(controls, text="Clear", command=self.clear_all).pack(
            side=tk.LEFT, padx=(0, 18)
        )
        ttk.Label(controls, text="Addr (octal) or Reg:").pack(side=tk.LEFT)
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
        ttk.Button(controls, text="Maintenance Panel", command=self.open_panel).pack(
            side=tk.LEFT, padx=(18, 0))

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
        ttk.Label(state, text="Designators:").grid(row=1, column=2, sticky=tk.W, pady=(6, 0))
        self.flags_label = ttk.Label(state, text="", font=("Consolas", 10))
        self.flags_label.grid(row=1, column=3, columnspan=5, sticky=tk.W, padx=8, pady=(6, 0))
        ttk.Label(state, text="Effective Y:").grid(row=2, column=0, sticky=tk.W, pady=(4, 0))
        self.y_label = ttk.Label(state, text="Y = 000000; B = 0000000; S = 0000000; EA = 00000000000")
        self.y_label.grid(row=2, column=1, columnspan=7, sticky=tk.W, padx=(8, 0), pady=(4, 0))
        state.grid_columnconfigure(8, weight=1)
        self._build_console(state).grid(row=0, column=9, rowspan=3, sticky=tk.E, padx=(20, 0))

        registers = ttk.Frame(main)
        registers.pack(fill=tk.BOTH, expand=True)
        registers.grid_columnconfigure(0, weight=1)
        registers.grid_columnconfigure(1, weight=1)
        registers.grid_columnconfigure(2, weight=1)
        registers.grid_rowconfigure(0, weight=1)

        task_panel = ttk.LabelFrame(registers, text="Task Mode", padding=8)
        task_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 3))
        self.task_panel = task_panel
        memory_panel = ttk.LabelFrame(registers, text="Memory", padding=8)
        memory_panel.grid(row=0, column=1, sticky="nsew", padx=3)
        interrupt_panel = ttk.LabelFrame(registers, text="Interrupt Mode", padding=8)
        interrupt_panel.grid(row=0, column=2, sticky="nsew", padx=(3, 0))
        self.interrupt_panel = interrupt_panel

        memory_bar = ttk.Frame(memory_panel)
        memory_bar.pack(fill=tk.X, pady=(0, 4))
        self.follow_p = tk.BooleanVar(value=True)
        ttk.Checkbutton(memory_bar, text="Follow P", variable=self.follow_p,
                        command=self._refresh_memory).pack(side=tk.LEFT)
        ttk.Label(memory_bar, text="Go to (octal):").pack(side=tk.LEFT, padx=(16, 4))
        self.goto_address = tk.StringVar(value="0")
        goto_entry = ttk.Entry(memory_bar, textvariable=self.goto_address, width=8,
                               font=("Consolas", 10))
        goto_entry.pack(side=tk.LEFT)
        goto_entry.bind("<Return>", lambda _e: self._memory_goto())
        ttk.Button(memory_bar, text="Go", width=4, command=self._memory_goto).pack(
            side=tk.LEFT, padx=4)
        memory_body = ttk.Frame(memory_panel)
        memory_body.pack(fill=tk.BOTH, expand=True)
        self.memory_top = 0
        self.memory_scroll = ttk.Scrollbar(memory_body, orient=tk.VERTICAL,
                                           command=self._memory_scrolled)
        self.memory_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        self.memory_tree = ttk.Treeview(
            memory_body,
            columns=("pointer", "address", "word_octal", "word_hex", "assembly", "basic"),
            show="headings",
            height=MEMORY_ROWS,
        )
        self.memory_tree.bind("<MouseWheel>", self._memory_wheel)
        for index, color in enumerate(LINE_COLORS):
            self.memory_tree.tag_configure(f"c{index}", background=color)
        self.memory_tree.heading("pointer", text="")
        self.memory_tree.heading("address", text="Address (octal)")
        self.memory_tree.heading("word_octal", text="Word (octal)")
        self.memory_tree.heading("word_hex", text="Word (hex)")
        self.memory_tree.heading("assembly", text="Disassembly")
        self.memory_tree.heading("basic", text="BASIC")
        self.memory_tree.column("pointer", width=25, minwidth=25, anchor=tk.CENTER)
        self.memory_tree.column("address", width=85, minwidth=85, anchor=tk.E)
        self.memory_tree.column("word_octal", width=105, minwidth=105, anchor=tk.E)
        self.memory_tree.column("word_hex", width=100, minwidth=100, anchor=tk.E)
        self.memory_tree.column("assembly", width=180, minwidth=180, anchor=tk.W)
        self.memory_tree.column("basic", width=50, minwidth=40, anchor=tk.CENTER)
        self.memory_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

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

    def _build_console(self, parent: ttk.LabelFrame) -> ttk.Frame:
        """Jump switches 1-3, the HALT (4-Stop) light, stop switches 5-7 with lights."""
        console = ttk.Frame(parent)
        groups = (
            ("JUMP", JUMP_SWITCHES, True, False),
            ("HALT", (HALT_LIGHT,), False, True),
            ("STOP", STOP_SWITCHES, True, True),
        )
        for column, (title, numbers, has_switch, has_light) in enumerate(groups):
            group = ttk.LabelFrame(console, text=title, padding=(6, 2))
            group.grid(row=0, column=column, sticky="ns", padx=4)
            for index, number in enumerate(numbers):
                if has_light:
                    led = Led(group)
                    led.grid(row=0, column=index, pady=(0, 2))
                    self.leds[number] = led
                if has_switch:
                    switch = ToggleSwitch(group, lambda on, n=number: self._set_switch(n, on))
                    switch.grid(row=1, column=index, padx=3)
                    self.switch_widgets[number] = switch
                ttk.Label(group, text=str(number), font=("TkDefaultFont", 9, "bold")).grid(
                    row=2, column=index
                )
        return console

    # ------------------------------------------------------------ BASIC panel

    def _build_basic_panel(self, parent: tk.Misc) -> ttk.LabelFrame:
        panel = ttk.LabelFrame(parent, text="BASIC", padding=8)
        ttk.Label(
            panel,
            text="Program is placed at address 0.  ARegX = accumulator AX (X = 0-7).",
            wraplength=360,
        ).pack(anchor=tk.W)
        self.basic_text = tk.Text(panel, width=46, height=16, font=("Consolas", 10),
                                  undo=True, wrap=tk.NONE)
        self.basic_text.insert("1.0", SAMPLE_BASIC)
        self.basic_text.pack(fill=tk.BOTH, expand=True, pady=(4, 6))
        for index, color in enumerate(LINE_COLORS):
            self.basic_text.tag_configure(f"bc{index}", background=color)
        self.basic_text.tag_configure("current", font=("Consolas", 10, "bold"),
                                      relief=tk.RAISED, borderwidth=1)
        self.basic_text.tag_raise("current")
        self.basic_text.bind("<<Modified>>", self._basic_modified)
        self.basic_row_colors: dict[int, int] = {}
        self.basic_loaded_source: str | None = None
        buttons = ttk.Frame(panel)
        buttons.pack(fill=tk.X)
        ttk.Button(buttons, text="Compile & Load", command=self.basic_load).pack(side=tk.LEFT)
        ttk.Button(buttons, text="Compile, Load & Run",
                   command=lambda: self.basic_load(run=True)).pack(side=tk.LEFT, padx=6)
        stepping = ttk.Frame(panel)
        stepping.pack(fill=tk.X, pady=(4, 0))
        ttk.Button(stepping, text="Step BASIC line", command=self.basic_step).pack(side=tk.LEFT)
        ttk.Button(stepping, text="Run BASIC", command=self.basic_run).pack(side=tk.LEFT, padx=6)
        ttk.Button(stepping, text="Save...", command=self.basic_save).pack(side=tk.RIGHT)
        ttk.Button(stepping, text="Open...", command=self.basic_open).pack(side=tk.RIGHT, padx=6)
        self.basic_status = ttk.Label(panel, text="", wraplength=360, foreground="#1a5e1a")
        self.basic_status.pack(anchor=tk.W, pady=(4, 4))
        tabs = ttk.Notebook(panel)
        tabs.pack(fill=tk.BOTH, expand=True)
        self.basic_listing = tk.Text(tabs, width=46, height=14, font=("Consolas", 9),
                                     wrap=tk.NONE, state=tk.DISABLED)
        self.basic_output = tk.Text(tabs, width=46, height=14, font=("Consolas", 9),
                                    wrap=tk.NONE, state=tk.DISABLED)
        tabs.add(self.basic_output, text="Output / Variables")
        tabs.add(self.basic_listing, text="Generated code")
        return panel

    @staticmethod
    def _set_text(widget: tk.Text, text: str) -> None:
        widget.configure(state=tk.NORMAL)
        widget.delete("1.0", tk.END)
        widget.insert("1.0", text)
        widget.configure(state=tk.DISABLED)

    def _basic_source_current(self) -> bool:
        return (self.basic_program is not None
                and self.basic_loaded_source == self.basic_text.get("1.0", "end-1c"))

    def _basic_clear_tags(self) -> None:
        for tag in [f"bc{i}" for i in range(len(LINE_COLORS))] + ["current"]:
            self.basic_text.tag_remove(tag, "1.0", tk.END)

    def _basic_apply_colors(self) -> None:
        self._basic_clear_tags()
        program = self.basic_program
        self.basic_row_colors = {}
        if program is None:
            return
        for index, row in enumerate(sorted(program.row_starts)):
            color = index % len(LINE_COLORS)
            self.basic_row_colors[row] = color
            self.basic_text.tag_add(f"bc{color}", f"{row}.0", f"{row}.0 lineend +1c")

    def _basic_modified(self, _event=None) -> None:
        self.basic_text.edit_modified(False)
        if self.basic_program is not None and not self._basic_source_current():
            self._basic_clear_tags()
            self.basic_status.configure(
                text="Source changed: Compile & Load again to update memory and colours.",
                foreground="#8a5a00")
            self._refresh_memory()

    def _refresh_basic_current(self) -> None:
        self.basic_text.tag_remove("current", "1.0", tk.END)
        program = self.basic_program
        if program is None or not self._basic_source_current():
            return
        row = program.rows.get(self.cpu.regs.p)
        if row is not None:
            self.basic_text.tag_add("current", f"{row}.0", f"{row}.0 lineend")
            self.basic_text.see(f"{row}.0")

    def _basic_ready(self) -> bool:
        if self.basic_program is None:
            self.basic_status.configure(text="Compile & Load a BASIC program first.",
                                        foreground="#8a5a00")
            return False
        if not self._basic_source_current():
            self.basic_status.configure(
                text="Source changed: Compile & Load again before stepping.",
                foreground="#8a5a00")
            return False
        if self.cpu.halted:
            if self.cpu.stop_reason == "HALT":
                self.basic_status.configure(
                    text="Program has ended (END). Compile & Load to run it again.",
                    foreground="#8a5a00")
                return False
            if self.cpu.stop_reason not in RESTARTABLE:
                return False
            self.cpu.restart()
        return True

    def basic_step(self) -> None:
        """Run machine instructions until the next BASIC line is reached."""
        if self.running or not self._basic_ready():
            return
        program = self.basic_program
        start_row = program.rows.get(self.cpu.regs.p)
        steps = 0
        try:
            while steps < BASIC_STEP_LIMIT:
                self.last_instruction_word = self.cpu.mem.read(self.cpu.regs.p)
                self.execute_one()
                steps += 1
                if self.cpu.halted:
                    break
                p = self.cpu.regs.p
                row = program.rows.get(p)
                at_line_start = not self.cpu.lower and program.row_starts.get(row) == p
                if row is not None and (row != start_row or at_line_start):
                    break
        except IllegalInstruction as error:
            self.status_label.configure(text=f"Halted: {error}")
        row = program.rows.get(self.cpu.regs.p)
        number = program.line_numbers.get(row) if row is not None else None
        if self.cpu.halted:
            message = f"Stopped after {steps} instructions: {self.cpu.stop_reason}"
        elif steps >= BASIC_STEP_LIMIT:
            message = f"Line still running after {steps} instructions (endless loop?)"
        else:
            where = f"line {number}" if number is not None else f"row {row}"
            message = f"Next: {where}  ({steps} machine instructions executed)"
        self.basic_status.configure(text=message, foreground="#1a5e1a")
        self.refresh()

    def basic_run(self) -> None:
        if self.running or not self._basic_ready():
            return
        self._start_run(basic=True)

    def basic_open(self, path: str | None = None) -> None:
        """Put a .bas file in the editor and compile it into memory at 0."""
        if path is None:
            path = filedialog.askopenfilename(
                title="Open BASIC program",
                filetypes=[("BASIC programs", "*.bas"), ("All files", "*.*")])
            if not path:
                return
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as error:
            self.basic_status.configure(text=f"Cannot open {path}: {error}", foreground="#b00020")
            return
        self.basic_text.delete("1.0", tk.END)
        self.basic_text.insert("1.0", text.rstrip("\n") + "\n")
        self.basic_text.edit_modified(False)
        self.basic_file = path
        self.basic_load()
        if self.basic_program is not None:
            self.basic_status.configure(
                text=f"{Path(path).name}: " + self.basic_status.cget("text"))

    def basic_save(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save BASIC program", defaultextension=".bas",
            initialfile=Path(getattr(self, "basic_file", "") or "program.bas").name,
            filetypes=[("BASIC programs", "*.bas"), ("All files", "*.*")])
        if not path:
            return
        Path(path).write_text(self.basic_text.get("1.0", "end-1c") + "\n", encoding="utf-8")
        self.basic_file = path
        self.basic_status.configure(text=f"Saved {Path(path).name}", foreground="#1a5e1a")

    def basic_load(self, run: bool = False) -> None:
        source = self.basic_text.get("1.0", tk.END)
        try:
            program = compile_basic(source)
        except BasicError as error:
            self.basic_status.configure(text=f"Error: {error}", foreground="#b00020")
            return
        self.clear_all()
        self.cpu.mem.load(program.words, 0)
        self.basic_program = program
        self.line_starts = set(program.row_starts.values())
        self.line_instruction_count = 0
        self.basic_loaded_source = self.basic_text.get("1.0", "end-1c")
        self._basic_apply_colors()
        lines = [f"{'ADDR':6}{'WORD':13}{'INSTRUCTION':26}BASIC"]
        previous = None
        for address, word, text, source_line in program.listing:
            shown = source_line if source_line != previous else ""
            previous = source_line
            lines.append(f"{address:05o} {word:011o}  {text:25} {shown}")
        lines.append("")
        lines.append(f"Data from {program.code_length:05o}:")
        for name, address in program.variables.items():
            lines.append(f"  {address:05o}  {name}")
        for name, address in program.string_variables.items():
            lines.append(f"  {address:05o}  {name}  (string, 9 words)")
        if program.output_capacity:
            lines.append(f"  {program.output_address:05o}  PRINT text "
                         f"({program.output_capacity} characters, count in B3)")
        if program.routines:
            lines.append("")
            lines.append("Run-time routines: " + ", ".join(program.routines))
        self._set_text(self.basic_listing, "\n".join(lines))
        self.basic_status.configure(
            text=(f"Loaded {program.code_length} words of code at 00000. Working registers "
                  f"A{program.work_register}/A{(program.work_register + 1) & 7}."),
            foreground="#1a5e1a",
        )
        self.refresh()
        if run:
            self.run()

    def _refresh_basic_output(self) -> None:
        program = self.basic_program
        if program is None:
            return
        lines = []
        if program.output_capacity:
            text = program.output_text(self.cpu.mem.read)
            lines.append("PRINT output:")
            shown = text.expandtabs(8).split("\n")
            if shown and shown[-1] == "":
                shown.pop()
            lines.extend(f"  {line}" for line in shown)
            if not text:
                lines.append("  (nothing yet)")
            lines.append("")
        lines.append(f"{'Variable':10}{'Addr':7}{'Decimal':>13}  Octal")
        for name, address in program.variables.items():
            word = self.cpu.mem.read(address)
            lines.append(f"{name:10}{address:05o}  {to_int(word):>13}  {word:011o}")
        if program.string_variables:
            lines.append("")
            lines.append(f"{'String':10}{'Addr':7}{'Len':>4}  Text")
            for name, address in program.string_variables.items():
                value = read_string(self.cpu.mem.read, address)
                lines.append(f"{name:10}{address:05o}  {len(value):>4}  \"{value}\"")
        regs = [i for i in range(8) if f"AREG{i}" in self.basic_text.get("1.0", tk.END).upper()]
        if regs:
            lines.append("")
            for i in regs:
                word = self.cpu.task_regs.a[i]
                lines.append(f"{'AReg' + str(i):10}{'':7}{to_int(word):>13}  {word:011o}")
        self._set_text(self.basic_output, "\n".join(lines))

    def _set_switch(self, number: int, on: bool) -> None:
        if on:
            self.switches.add(number)
        else:
            self.switches.discard(number)

    def _refresh_console(self) -> None:
        for number, switch in self.switch_widgets.items():   # may be flipped on the panel
            if switch.on != (number in self.switches):
                switch.set(number in self.switches)
        lit = self.cpu.stop_indicator if self.cpu.halted else None
        for number, led in self.leds.items():
            led.set(number == lit)

    def load_demo(self) -> None:
        """Load a short Format I program exercising the k designators."""
        self._end_run()
        self.cpu = CPU(Memory(GUI_MEMORY_WORDS))
        self.cpu.switches = self.switches
        self.basic_program = None
        self.line_starts = set()
        self.line_instruction_count = 0
        self._basic_clear_tags()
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
        self._end_run()
        self.cpu = CPU(Memory(self.cpu.mem.size))
        self.cpu.switches = self.switches
        self.cpu.reset()
        self.basic_program = None
        self.line_starts = set()
        self.line_instruction_count = 0
        if hasattr(self, "basic_text"):
            self._basic_clear_tags()
        self.follow_p.set(True)
        self.last_instruction_word = 0
        self.demo_instruction_count = 0
        self.refresh()

    REGISTER_WIDTHS = {"A": 32, "B": 19, "S": 18}

    def set_register(self, bank: str, index: int, value: int) -> None:
        """Set A/B/S register in the active mode, masked to its hardware width."""
        bank = bank.upper()
        registers = {"A": self.cpu.regs.a, "B": self.cpu.regs.b, "S": self.cpu.regs.s}[bank]
        registers[index] = value & ((1 << self.REGISTER_WIDTHS[bank]) - 1)

    def deposit(self) -> None:
        """Write one octal word into memory or a register (Addr box = A0..S7)."""
        target = self.deposit_addr.get().strip()
        try:
            word = int(self.deposit_word.get(), 8)
            if target[:1].upper() in ("A", "B", "S"):
                index = int(target[1:])
                if not 0 <= index < 8:
                    raise ValueError(f"register {target} must be 0-7")
                self.set_register(target[0], index, word)
                self.refresh()
                return
            address = int(target, 8)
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

        half = "L" if self.cpu.lower else "U"
        self.program_counter_label.configure(text=f"{self.cpu.regs.p:06o} {half}")
        cpu = self.cpu
        self.flags_label.configure(
            text=(
                f"CD: {'EQUAL' if cpu.equal else 'NOT EQUAL'}, "
                f"{'>=' if cpu.greater_or_equal else '<'}, "
                f"{'WITHIN' if cpu.within_limits else 'OUTSIDE'}   "
                f"OD: {'SET' if cpu.overflow else 'clear'}"
            )
        )
        self.cycle_label.configure(text=str(self.cpu.cycles))
        self.mode_label.configure(text=self.cpu.mode.upper())
        self.asr_label.configure(text=self._format_octal(self.cpu.asr, 32))
        self._refresh_y_calculation()
        self._refresh_console()
        self._refresh_basic_output()
        self._refresh_basic_current()
        self.task_panel.configure(
            text="Task Mode - ACTIVE" if self.cpu.mode == "task" else "Task Mode"
        )
        self.interrupt_panel.configure(
            text="Interrupt Mode - ACTIVE"
            if self.cpu.mode == "interrupt"
            else "Interrupt Mode"
        )
        if self.cpu.halted:
            self.status_label.configure(text=f"Stopped: {self.cpu.stop_reason}")
        elif self.demo_instruction_count and self.cpu.cycles >= self.demo_instruction_count:
            self.status_label.configure(text="Demo Complete")
        else:
            self.status_label.configure(text="Running" if self.running else self.status_note)
        self._refresh_memory()

    @staticmethod
    def _format_octal(value: int, bits_wide: int) -> str:
        mask = (1 << bits_wide) - 1
        octal_width = (bits_wide + 2) // 3
        return f"{value & mask:0{octal_width}o}"

    def _refresh_y_calculation(self) -> None:
        word = self.last_instruction_word
        inst = decode(word)
        entry = None if is_half_opcode(inst.f) else lookup(inst)
        if entry is None or entry.fmt != "I":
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
                text += "  (i=1: Y points to an indirect address word)"
        self.y_label.configure(text=text)

    # ------------------------------------------------------------ memory view

    def _memory_limit(self) -> int:
        return max(0, self.cpu.mem.size - MEMORY_ROWS)

    def _memory_show(self, top: int, follow: bool = False) -> None:
        self.memory_top = max(0, min(top, self._memory_limit()))
        self.follow_p.set(follow)
        self._refresh_memory()

    def _memory_scrolled(self, *args) -> None:
        if args[0] == "moveto":
            top = int(float(args[1]) * self.cpu.mem.size)
        else:
            amount = int(args[1]) * (MEMORY_ROWS - 2 if args[2] == "pages" else 1)
            top = self.memory_top + amount
        self._memory_show(top)

    def _memory_wheel(self, event) -> str:
        self._memory_show(self.memory_top - 3 * (event.delta // 120))
        return "break"

    def _memory_goto(self) -> None:
        try:
            address = int(self.goto_address.get(), 8)
        except ValueError:
            self.status_label.configure(text="Go to: enter an octal address")
            return
        self._memory_show(address - 2)

    def _basic_color_of_address(self, address: int) -> int | None:
        program = self.basic_program
        if program is None or not self._basic_source_current():
            return None
        row = program.rows.get(address)
        return None if row is None else self.basic_row_colors.get(row)

    def _refresh_memory(self) -> None:
        p = self.cpu.regs.p
        if self.follow_p.get() and not (self.memory_top + 2 <= p < self.memory_top + MEMORY_ROWS - 2):
            self.memory_top = max(0, min(p - MEMORY_ROWS // 2, self._memory_limit()))
        first = self.memory_top
        last = min(self.cpu.mem.size, first + MEMORY_ROWS)
        self.memory_tree.delete(*self.memory_tree.get_children())
        program = self.basic_program if self._basic_source_current() else None
        for address in range(first, last):
            word = self.cpu.mem.read(address)
            color = self._basic_color_of_address(address)
            line = ""
            if program is not None and address in program.rows:
                number = program.line_numbers.get(program.rows[address])
                line = "" if number is None else str(number)
            item = self.memory_tree.insert(
                "",
                tk.END,
                values=(
                    ">" if address == p else "",
                    f"{address:06o}",
                    f"{word:011o}",
                    f"0x{word:08X}",
                    disassemble(word),
                    line,
                ),
                tags=(f"c{color}",) if color is not None else (),
            )
            if address == p:
                self.memory_tree.selection_set(item)
        size = self.cpu.mem.size
        self.memory_scroll.set(first / size, last / size)

    def step(self) -> None:
        if self.running:
            return
        if self.demo_instruction_count and self.cpu.cycles >= self.demo_instruction_count:
            self.status_label.configure(text="Demo Complete")
            return
        self.cpu.restart()  # continue after HALT / wait / stop switch
        if self.cpu.halted:
            return
        try:
            address = self.cpu.regs.p
            self.last_instruction_word = self.cpu.mem.read(address) & 0xFFFFFFFF
            self.execute_one()
        except IllegalInstruction as error:
            self.status_label.configure(text=f"Halted: {error}")
        self.refresh()

    def run(self) -> None:
        if self.running:
            return
        if self.demo_instruction_count and self.cpu.cycles >= self.demo_instruction_count:
            self.status_label.configure(text="Demo Complete")
            return
        self._start_run(basic=False)

    # ------------------------------------------------------------ running, STOP, MASTER CLEAR

    def execute_one(self) -> None:
        """Execute one UYK-7 instruction, counting it within its BASIC line: the
        instruction at a line's first address is number 1 (SEQUENCE CONTROL lamps)."""
        if not self.cpu.lower and self.cpu.regs.p in self.line_starts:
            self.line_instruction_count = 1
        elif self.line_starts:
            self.line_instruction_count += 1
        self.cpu.step()

    def _start_run(self, basic: bool) -> None:
        """Run in time slices (RUN_SLICE_MS) so the windows, STOP and MASTER CLEAR
        keep working while the program runs; it ends on a halt or a STOP."""
        self.cpu.restart()            # continue after HALT / wait / stop switch
        if self.cpu.halted:
            self.refresh()
            return
        self.running = True
        self.run_basic = basic
        self.status_note = "Ready"
        self.stop_requested = False
        self.status_label.configure(text="Running")
        self._run_job = self.root.after(1, self._run_slice)

    def _at_basic_line_start(self) -> bool:
        program = self.basic_program
        if program is None:
            return True
        p = self.cpu.regs.p
        row = program.rows.get(p)
        return not self.cpu.lower and row is not None and program.row_starts.get(row) == p

    def _run_slice(self) -> None:
        self._run_job = None
        if not self.running:
            return
        deadline = time.perf_counter() + RUN_SLICE_MS / 1000
        try:
            while time.perf_counter() < deadline:
                for _ in range(500):
                    if self.cpu.halted:
                        self._finish_run(f"Stopped: {self.cpu.stop_reason}")
                        return
                    if self.stop_requested and (not self.stop_at_line
                                                or self._at_basic_line_start()):
                        self._finish_run("Stopped by STOP")
                        return
                    if (self.demo_instruction_count
                            and self.cpu.cycles >= self.demo_instruction_count):
                        self._finish_run("Demo Complete")
                        return
                    self.last_instruction_word = self.cpu.mem.read(self.cpu.regs.p) & 0xFFFFFFFF
                    self.execute_one()
        except IllegalInstruction as error:
            self._finish_run(f"Halted: {error}")
            return
        self.refresh()
        self._run_job = self.root.after(1, self._run_slice)

    def _finish_run(self, message: str) -> None:
        self.running = False
        self.stop_requested = False
        self.status_note = message
        self.status_label.configure(text=message)
        if self.run_basic and hasattr(self, "basic_status"):
            where = ""
            if self.basic_program is not None:
                row = self.basic_program.rows.get(self.cpu.regs.p)
                number = self.basic_program.line_numbers.get(row) if row is not None else None
                if number is not None and not self.cpu.halted:
                    where = f", next line {number}"
            self.basic_status.configure(
                text=f"Run: {message} after {self.cpu.cycles} instructions{where}",
                foreground="#1a5e1a")
        self.refresh()

    def _end_run(self) -> None:
        """Abandon a run in progress at once (Clear, load, MASTER CLEAR)."""
        if self._run_job is not None:
            self.root.after_cancel(self._run_job)
            self._run_job = None
        self.running = False
        self.stop_requested = False

    def request_stop(self, basic: bool = False) -> None:
        """STOP: end the run after the current UYK-7 instruction, or (basic=True)
        once the current BASIC line has finished, i.e. at the next line start."""
        if not self.running:
            self.status_label.configure(text="STOP: not running")
            return
        self.stop_at_line = basic and self.basic_program is not None
        self.stop_requested = True

    def master_clear(self) -> None:
        """MASTER CLEAR: stop, reset the machine (registers, P = 0, stop lights) and
        reload the BASIC program, so the next start begins it from the beginning."""
        self._end_run()
        self.cpu.reset()
        self.line_instruction_count = 0
        program = self.basic_program
        if program is not None:
            self.cpu.mem.load(program.words, 0)     # fresh variables and PRINT buffer
        self.last_instruction_word = 0
        self.follow_p.set(True)
        self.status_note = "MASTER CLEAR"
        self.status_label.configure(text="MASTER CLEAR")
        if hasattr(self, "basic_status"):
            self.basic_status.configure(text="MASTER CLEAR: ready at the start",
                                        foreground="#1a5e1a")
        self.refresh()


def main(
    blank: bool = False,
    deposits: list[tuple[int, int]] | None = None,
    regs: list[tuple[str, int, int]] | None = None,
    basic_file: str | None = None,
    panel: bool = False,
    cyd: bool = False,
) -> None:
    root = tk.Tk()
    CPUWindow(root, blank=blank, deposits=deposits, regs=regs, basic_file=basic_file,
              panel=panel, cyd=cyd)
    root.mainloop()


if __name__ == "__main__":
    main()
