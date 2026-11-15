"""Front panels for the AN/UYK-7 emulator, in their own Tk windows.

A panel is a FrontPanel subclass registered in PANELS, so other panel
layouts can be added or swapped in later. The first one is the maintenance
panel, laid out after docs/panel_image.jpg. Most of it is a non-functional
mock-up for now; the CM ADDRESS SELECT box is live:

    bits 6-0  lamp push-buttons, each toggles one bit of the control-memory
              address (000-177 octal) and lights while that bit is set
    CLEAR     clears the address
    The print area (the screen, lower left) shows the selected CM address,
    the register it names and that register's contents, refreshed in real
    time while the CPU runs.

Run standalone with:  python -m uyk7.panel
"""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from .cpu import CPU, cmr_name
from .isa import ADDRESS_MASK
from .widgets import Jack, Knob, LampButton, Led, ThreeWaySwitch, ToggleSwitch
from .word import to_int

PANEL_BG = "#141414"
RULE = "#d9d9d9"
INK = "#f2f2f2"
SCREEN_BG = "#061206"
SCREEN_INK = "#5dff7a"
FONT = ("Arial", 8)
TITLE_FONT = ("Arial", 9)
REFRESH_MS = 100
LAMP = 26
TITLE_DROP = 6        # box titles sit this many pixels below the top rule, as in the photo

CpuProvider = Callable[[], CPU]

# Item: (kind, label above, label below). Kinds: lamp, red, green, white,
# switch, switch3 (three-position: latching up, momentary down), switch3m (momentary
# down only, rest in the middle), jack, knob (speed control), mark (octal triangle).
Item = tuple[str, str, str]


def lamps(*names: str, above: bool = False) -> list[Item]:
    return [("lamp", n, "") if above else ("lamp", "", n) for n in names]


IO_LOWER = ["37", "36", "33", "32", "31", "30", "29", "28", "27", "26", "25", "24",
            "23", "22", "21", "20", "19", "18"]

# Rows of boxes: (title, rows of items). Taken from docs/panel_image.jpg.
MAINTENANCE_LAYOUT: list[list[tuple[str, list[list[Item]]]]] = [
    [
        ("", [[("switch", "MAINT", "OP")]]),
        ("OVER TEMP", [[("red", "", "")]]),
        ("ON LINE", [[("white", "", "")]]),
        ("RUN", [[("green", "", "")]]),
        ("FAULT", [[("red", "PWR", ""), ("red", "PROGRAM", ""), ("red", "HDW", "")]]),
        ("IND TEST", []),                   # live box: lamp test
    ],
    [
        ("", [[("lamp", "MON", "CHAIN")]]),
        ("I/O CONTROLLER", [[("lamp", str(top), low) for top, low in
                             zip(range(17, -1, -1), IO_LOWER)] + [("lamp", "", "CLEAR")]]),
    ],
    [
        ("I/O TIMING", [lamps("11", "21", "31", "41")]),
        ("REGISTER SELECT", [lamps("CMP", "CMU", "CML", "DIRU", "DIRL", "SEL 2")]),
        ("CM ADDRESS SELECT/SELECT 2", [[("lamp", top, low) for top, low in
                                         zip("543210", ["CAR", "ILR", "CHAN", "CHAIN", "1", "0"])]
                                        + [("lamp", "", "CLEAR")]]),
    ],
    [
        ("I/O SEQUENCE CONTROL", [lamps("REQ STORE", "BUFFER", "INST", "EXECUTE", "SCAN")]),
        ("MODE", [lamps("RUN", "SEQ", "PHASE")]),
        ("", [[("jack", "DISCONNECT", "RTC"), ("jack", "LSO", "START"),
               ("jack", "I/O", "CLEAR")]]),
    ],
    [
        ("CENTRAL PROCESSOR REGISTER", []),  # live box
        ("REGISTER SELECT", []),             # live box
    ],
    [
        ("MAIN TIMING", [lamps("11", "21", "31")]),
        ("ARITHMETIC SEQUENCE", [lamps("KU1", "KL1", "KU2", "KL2", "KU3", "KL3", "KU4", "KL4",
                                       "AKU1", "AKU2", "AKU3", "AKU4")]),
        ("CM ADDRESS SELECT", []),          # live box, built by MaintenancePanel
    ],
]

# Lower right of the panel: three COLUMNS of boxes (as in the photo the box edges do
# not line up across columns, and STOP is one tall box: lamps 4-7 over switches 5-7).
# A box with no rows is built by a MaintenancePanel method (see lower_live).

LOWER_COLUMNS: list[list[tuple[str, list[list[Item]]]]] = [
    [
        ("BREAKPOINT", [[("lamp", "", "STOP"), ("jack", "PROGRAM", "MANUAL")]]),
        ("BOOTSTRAP", []),
        ("JUMP", [[("switch", "", "1"), ("switch", "", "2"), ("switch", "", "3")]]),
    ],
    [
        ("DISCONNECT", [[("jack", "", "B7"), ("jack", "", "P"), ("jack", "TEST", "")]]),
        ("STOP", []),
    ],
    [
        ("SEQUENCE CONTROL", [lamps("INT", "I", "IA", "OP1", "OP2", "CLEAR")]),
        ("MODE", []),          # live: BASIC RUN/STEP, UYK-7 RUN/STEP (not as in the photo)
        ("", [[("knob", "LSO", "CONTROL"), ("switch3m", "", "STOP"), ("switch3", "LSO", "START"),
               ("switch3m", "MASTER", "CLEAR")]]),
    ],
]


class FrontPanel(tk.Toplevel):
    """Base class for a front panel window bound to a CPU (via a provider)."""

    title_text = "AN/UYK-7 Panel"

    def __init__(self, master: tk.Misc, cpu_provider: CpuProvider,
                 on_change: Callable[[], None] | None = None,
                 actions: dict | None = None) -> None:
        super().__init__(master, background=PANEL_BG)
        self.cpu_provider = cpu_provider
        self.on_change = on_change      # called after the panel changes CPU state
        # what LSO START does in each MODE, e.g. {("BASIC", "RUN"): window.basic_run},
        # plus "STOP" (called with basic=True/False) and "MASTER CLEAR"
        self.actions = actions or {}
        self.all_lamps: list[LampButton | Led] = []
        self.title(self.title_text)
        self._alive = True
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.build()
        self.refresh()
        self.after(REFRESH_MS, self._tick)

    # subclasses provide these
    def build(self) -> None:
        raise NotImplementedError

    def refresh(self) -> None:
        pass

    def _tick(self) -> None:
        if not self._alive:
            return
        try:
            self.refresh()
        finally:
            self.after(REFRESH_MS, self._tick)

    def close(self) -> None:
        self._alive = False
        job = getattr(self, "_chase_job", None)
        if job is not None:
            self.after_cancel(job)
        self.destroy()

    def bring_to_front(self) -> None:
        """Raise the panel above the other windows (briefly topmost, so Windows
        really paints it on top, then a normal window again)."""
        if not self._alive or not self.winfo_exists():
            return
        self.deiconify()
        self.lift()
        self.attributes("-topmost", True)
        self.after(200, lambda: self._alive and self.attributes("-topmost", False))
        self.focus_force()

    def changed(self) -> None:
        """The panel altered CPU state: redraw it and tell the main window."""
        self.refresh()
        if self.on_change:
            self.on_change()

    def lamp_test(self, on: bool) -> None:
        """Light every lamp (IND TEST) without touching any register."""
        for lamp in self.all_lamps:
            lamp.set_test(on)

    # ------------------------------------------------------------ drawing helpers

    def box(self, parent: tk.Misc, title: str, title_drop: int = TITLE_DROP) -> tk.Frame:
        """A ruled box; title_drop lowers its title by that many pixels."""
        frame = tk.Frame(parent, background=PANEL_BG, highlightthickness=1,
                         highlightbackground=RULE, highlightcolor=RULE, padx=6, pady=2)
        if title:
            tk.Label(frame, text=title, font=TITLE_FONT, foreground=INK,
                     background=PANEL_BG).pack(side=tk.TOP, pady=(title_drop, 0))
        return frame

    def label(self, parent: tk.Misc, text: str) -> tk.Label:
        return tk.Label(parent, text=text, font=FONT, foreground=INK, background=PANEL_BG,
                        padx=0, pady=0)

    def item(self, parent: tk.Misc, kind: str, above: str, below: str,
             command: Callable[[], None] | None = None, **lamp_options) -> tk.Widget:
        cell = tk.Frame(parent, background=PANEL_BG)
        self.label(cell, above).pack(side=tk.TOP)
        if kind == "lamp":
            widget = LampButton(cell, command=command, size=LAMP, background=PANEL_BG,
                                **lamp_options)
            self.all_lamps.append(widget)
        elif kind in ("red", "green", "white"):
            widget = Led(cell, color=kind, size=22, background=PANEL_BG)
            self.all_lamps.append(widget)
        elif kind == "switch":
            widget = ToggleSwitch(cell, background=PANEL_BG, show_text=False, plate="#222222")
        elif kind in ("switch3", "switch3m"):
            widget = ThreeWaySwitch(cell, background=PANEL_BG, plate="#222222",
                                    latching=kind == "switch3")
        elif kind == "jack":
            widget = Jack(cell, background=PANEL_BG)
        elif kind == "knob":
            widget = Knob(cell, background=PANEL_BG, command=command)
        else:  # mark
            widget = tk.Label(cell, text="▲", font=("Arial", 7), foreground=INK,
                              background=PANEL_BG)
        widget.pack(side=tk.TOP, padx=3)
        self.label(cell, below).pack(side=tk.TOP)
        cell.widget = widget  # type: ignore[attr-defined]
        widget.panel_name = f"{above} {below}".strip()  # type: ignore[attr-defined]
        return cell

    def fill_box(self, frame: tk.Frame, rows: list[list[Item]]) -> list[tk.Widget]:
        """Lay out rows of items; returns the widgets (lamp, switch, ...) in order."""
        widgets = []
        for items in rows:
            line = tk.Frame(frame, background=PANEL_BG)
            line.pack(side=tk.TOP, pady=1)
            for kind, above, below in items:
                cell = self.item(line, kind, above, below)
                cell.pack(side=tk.LEFT, anchor=tk.S)
                widgets.append(cell.widget)
        return widgets


# Central Processor Register octal marks, from the photo: (row, bit to the LEFT of the gap).
# "up" = triangle pointing up, low in the gap; "down" = pointing down, high in the gap.
CP_MARKS_UP = {"top": (30, 27, 24, 21, 18), "bottom": (15, 12, 9, 6, 3)}
CP_MARKS_DOWN = {"top": (29, 26, 23, 20, 17), "bottom": (16, 13)}
REGISTER_SELECT = (("D", "Q", "M", "U"), ("Y", "R", "CM", "P"))
# REGISTER SELECT -> (CPU attribute, width in bits). The lamps can flip these bits
# and CLEAR zeroes the register; the CPU reloads them as instructions execute.
CPU_REGISTERS = {
    "U": ("u", 32),    # instruction register
    "D": ("d", 32),    # operand created (k field, constant, or word at Y)
    "Q": ("q", 32),    # second word of a two-word operand
    "M": ("m", 18),    # operand address being sent to memory
    "Y": ("y", 18),    # final operand address computed
    "R": ("r", 16),    # repeat counter (RP)
}
MODE_BUTTONS = (("BASIC", ("RUN", "STEP")), ("UYK-7", ("RUN", "STEP")))
MODE_DEFAULT = ("BASIC", "RUN")


class MaintenancePanel(FrontPanel):
    """The UYK-7 maintenance panel (docs/panel_image.jpg).

    Live boxes: CM ADDRESS SELECT, REGISTER SELECT, CENTRAL PROCESSOR REGISTER
    (CLEAR zeroes the displayed register) and IND TEST (lamp test).
    """

    title_text = "AN/UYK-7 Maintenance Panel"
    CM_BITS = 7       # control memory addresses 000-177 octal

    def build(self) -> None:
        self.cm_address = 0
        self.cm_lamps: dict[int, LampButton] = {}
        self.register_select = "P"
        self.select_lamps: dict[str, LampButton] = {}
        self.cp_lamps: dict[int, list[LampButton]] = {}
        body = tk.Frame(self, background=PANEL_BG, padx=10, pady=10,
                        highlightthickness=2, highlightbackground=RULE)
        body.pack(fill=tk.BOTH, expand=True, padx=8, pady=8)

        for row in MAINTENANCE_LAYOUT:
            line = tk.Frame(body, background=PANEL_BG)
            line.pack(side=tk.TOP, fill=tk.X)
            for title, rows in row:
                frame = self.box(line, title)
                frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                live = {"CM ADDRESS SELECT": self.build_cm_address,
                        "IND TEST": self.build_ind_test,
                        "CENTRAL PROCESSOR REGISTER": self.build_cp_register,
                        "REGISTER SELECT": self.build_register_select}
                if not rows and title in live:
                    live[title](frame)
                else:
                    widgets = self.fill_box(frame, rows)
                    if title == "ARITHMETIC SEQUENCE":
                        self.arith_lamps = widgets
                    elif title == "MAIN TIMING":
                        self.timing_lamps = widgets     # I1, I2, I3
                    elif title == "RUN":
                        self.run_lamp = widgets[0]      # green: a run is in progress

        lower = tk.Frame(body, background=PANEL_BG)
        lower.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.build_screen(lower)
        right = tk.Frame(lower, background=PANEL_BG)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        lower_live = {"BOOTSTRAP": self.build_bootstrap, "STOP": self.build_stop,
                      "MODE": self.build_mode}
        for boxes in LOWER_COLUMNS:
            column = tk.Frame(right, background=PANEL_BG)
            column.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            for title, rows in boxes:
                frame = self.box(column, title)
                frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
                if not rows and title in lower_live:
                    lower_live[title](frame)
                else:
                    widgets = self.fill_box(frame, rows)
                    if title == "SEQUENCE CONTROL":
                        self.sequence_lamps = widgets   # indicators only
                    elif title == "JUMP":
                        self.jump_switches = {n: w for n, w in zip((1, 2, 3), widgets)}
                    for widget in widgets:
                        if isinstance(widget, Knob):
                            self.speed_knob = widget
                            widget.command = self.set_speed
                        elif isinstance(widget, ThreeWaySwitch):
                            handler = {"LSO START": self.start, "STOP": self.stop,
                                       "MASTER CLEAR": self.master_clear}[widget.panel_name]
                            widget.on_momentary = handler
                            setattr(self, {"LSO START": "lso_start", "STOP": "stop_switch",
                                           "MASTER CLEAR": "master_clear_switch"}
                                    [widget.panel_name], widget)
        # JUMP 1-3 and STOP 5-7 are the CPU's console switches (the same ones as
        # on the main window): JC / RJC and JSC / RJSC test them.
        self.console_switches = {**self.jump_switches, **self.stop_switches}
        for number, switch in self.console_switches.items():
            switch._command = lambda on, n=number: self.set_switch(n, on)
        self.chase_index = 0
        self._chase_job: str | None = None
        self.arith_lamps[0].set(True)
        self._schedule_chase()
        self.timing_phase = 0                 # next lamp to light: 0 = I1, 1 = I2, 2 = I3
        self.timing_pending = 0               # phases still to show
        self.timing_seen = self.cpu_provider().cycles
        self.after(self.TIMING_MS, self._timing_loop)

    # ------------------------------------------------------------ console switches

    def set_switch(self, number: int, on: bool) -> None:
        """A JUMP or STOP toggle on the panel was flipped."""
        switches = self.cpu_provider().switches
        if on:
            switches.add(number)
        else:
            switches.discard(number)
        self.changed()

    def refresh_console(self) -> None:
        """Toggles follow the CPU's switch settings (they may be flipped on the main
        window too); STOP lamp 4 = HALT, 5-7 = stopped by that stop switch."""
        cpu = self.cpu_provider()
        for number, switch in getattr(self, "console_switches", {}).items():
            if switch.on != (number in cpu.switches):
                switch.set(number in cpu.switches)
        lit = cpu.stop_indicator if cpu.halted else None
        for number, lamp in getattr(self, "stop_lamps", {}).items():
            lamp.set(number == lit)
        running = self.actions.get("RUNNING")
        if hasattr(self, "run_lamp"):
            self.run_lamp.set(bool(running and running()))

    # ------------------------------------------------------------ SEQUENCE CONTROL

    def refresh_sequence(self) -> None:
        """SEQUENCE CONTROL lamps (labels kept as on the panel, used here for
        another purpose): the n-th UYK-7 instruction of the current BASIC line
        lights lamp n, INT I IA OP1 OP2 CLEAR, wrapping round after the sixth.
        Indicators only; all off when no BASIC program is loaded."""
        lamps = getattr(self, "sequence_lamps", None)
        if not lamps:
            return
        source = self.actions.get("LINE COUNT")
        count = source() if source else 0
        lit = (count - 1) % len(lamps) if count else None
        for index, lamp in enumerate(lamps):
            lamp.set(index == lit)

    # ------------------------------------------------------------ MAIN TIMING

    # Every UYK-7 instruction executed (any MODE: step, run, BASIC step or run) is
    # shown as I1 -> I2 -> I3, one lamp at a time, TIMING_MS per phase. A run executes
    # far more instructions than can be shown, so at most TIMING_BACKLOG instructions
    # queue up: while running, the lamps simply keep sequencing.
    TIMING_MS = 80
    TIMING_BACKLOG = 4

    def timing_tick(self) -> None:
        """One phase of the MAIN TIMING display (called every TIMING_MS)."""
        cycles = self.cpu_provider().cycles
        if cycles < self.timing_seen:             # MASTER CLEAR / new CPU: count restarted
            self.timing_seen = cycles
        executed = cycles - self.timing_seen
        self.timing_seen = cycles
        if executed:
            # whole I1-I2-I3 sequences, keeping the one in progress in step
            self.timing_pending = min(self.timing_pending + 3 * executed,
                                      self.timing_pending % 3 + 3 * self.TIMING_BACKLOG)
        if self.timing_pending:
            for phase, lamp in enumerate(self.timing_lamps):
                lamp.set(phase == self.timing_phase)
            self.timing_phase = (self.timing_phase + 1) % 3
            self.timing_pending -= 1
        else:
            for lamp in self.timing_lamps:
                lamp.set(False)
            self.timing_phase = 0

    def _timing_loop(self) -> None:
        if not self._alive:
            return
        try:
            self.timing_tick()
        finally:
            self.after(self.TIMING_MS, self._timing_loop)

    # ------------------------------------------------------------ SPEED CONTROL test

    # Chaser across the ARITHMETIC SEQUENCE lamps, paced by the LSO CONTROL knob:
    # 10 % = 1 step/s (MIN) up to 100 % = 20 steps/s (MAX), each 10 % click about
    # x1.4 faster (geometric, so every click feels like the same change); 0 % = stopped.
    CHASE_MIN_RATE, CHASE_MAX_RATE = 1.0, 20.0

    @classmethod
    def chase_interval_ms(cls, percent: int) -> int | None:
        """Milliseconds per chaser step at a knob setting, or None when stopped."""
        if percent <= 0:
            return None
        ratio = cls.CHASE_MAX_RATE / cls.CHASE_MIN_RATE
        rate = cls.CHASE_MIN_RATE * ratio ** ((percent - 10) / 90)
        return round(1000 / rate)

    def set_speed(self, percent: int) -> None:
        """Knob moved: re-time the chaser at once (no waiting out a slow step)."""
        self._schedule_chase()

    def chase_step(self) -> None:
        """Move the single lit lamp one place to the right (wrapping round)."""
        self.arith_lamps[self.chase_index].set(False)
        self.chase_index = (self.chase_index + 1) % len(self.arith_lamps)
        self.arith_lamps[self.chase_index].set(True)

    def _schedule_chase(self) -> None:
        if self._chase_job is not None:
            self.after_cancel(self._chase_job)
            self._chase_job = None
        interval = self.chase_interval_ms(self.speed_knob.value)
        if interval is not None:
            self._chase_job = self.after(interval, self._chase_tick)

    def _chase_tick(self) -> None:
        self._chase_job = None
        if not self._alive:
            return
        self.chase_step()
        self._schedule_chase()

    # ------------------------------------------------------------ BOOTSTRAP, STOP (layout)

    def build_bootstrap(self, frame: tk.Frame) -> None:
        """Selector jack with its positions 1 / 0 / 2 stacked on its left, then the
        AUTO REC / MANUAL jack (dummies)."""
        line = tk.Frame(frame, background=PANEL_BG)
        line.pack(side=tk.TOP, expand=True, pady=2)
        positions = tk.Frame(line, background=PANEL_BG)
        positions.pack(side=tk.LEFT, padx=(0, 2))
        for text in ("1", "0", "2"):
            self.label(positions, text).pack(side=tk.TOP)
        Jack(line, background=PANEL_BG).pack(side=tk.LEFT, padx=(0, 14))
        self.item(line, "jack", "AUTO REC", "MANUAL").pack(side=tk.LEFT)

    def build_mode(self, frame: tk.Frame) -> None:
        """MODE (an intentional change from the photo): four radio push-buttons,
        BASIC RUN / STEP and UYK-7 RUN / STEP; exactly one is lit at a time."""
        grid = tk.Frame(frame, background=PANEL_BG)
        grid.pack(side=tk.TOP, pady=(0, 2))
        self.mode = MODE_DEFAULT
        self.mode_lamps: dict[tuple[str, str], LampButton] = {}
        for group, (system, actions) in enumerate(MODE_BUTTONS):
            self.label(grid, system).grid(row=0, column=2 * group, columnspan=2)
            for offset, action in enumerate(actions):
                column = 2 * group + offset
                grid.grid_columnconfigure(column, uniform="mode", minsize=40)
                cell = self.item(grid, "lamp", "", action,
                                 command=lambda m=(system, action): self.select_mode(m))
                cell.winfo_children()[0].pack_forget()   # no blank line above the lamp:
                # BASIC / UYK-7 sit as close above it as RUN / STEP sit below
                cell.grid(row=1, column=column, sticky=tk.S,
                          padx=(10 if group and not offset else 0, 0))
                self.mode_lamps[(system, action)] = cell.widget

    def select_mode(self, mode: tuple[str, str]) -> None:
        """Radio behaviour: lighting one MODE button turns the other three off.

        MODE only enables: nothing happens until LSO START is pushed down."""
        self.mode = mode
        self.refresh()

    def start(self) -> None:
        """LSO START pushed down (momentary): do what the MODE selection calls for,
        the same as the main window's Run BASIC / Step BASIC line / Run / Step."""
        action = self.actions.get(self.mode)
        if action is not None:
            action()
            self.refresh()

    def stop(self) -> None:
        """STOP pushed down (momentary): end a run once the current instruction
        (UYK-7 modes) or the current BASIC line (BASIC modes) has finished."""
        action = self.actions.get("STOP")
        if action is not None:
            action(self.mode[0] == "BASIC")
            self.refresh()

    def master_clear(self) -> None:
        """MASTER CLEAR pushed down (momentary): stop and reset the machine to the start."""
        action = self.actions.get("MASTER CLEAR")
        if action is not None:
            action()
            self.refresh()

    def build_stop(self, frame: tk.Frame) -> None:
        """One tall box: lamps 4-7 on top, toggle switches 5-7 directly under lamps 5-7."""
        grid = tk.Frame(frame, background=PANEL_BG)
        grid.pack(side=tk.TOP, expand=True)
        self.stop_lamps: dict[int, LampButton] = {}
        self.stop_switches: dict[int, ToggleSwitch] = {}
        for column, number in enumerate((4, 5, 6, 7)):
            grid.grid_columnconfigure(column, uniform="stop", minsize=44)
            lamp = self.item(grid, "lamp", "", str(number))
            lamp.grid(row=0, column=column, sticky=tk.S, pady=(2, 12))
            self.stop_lamps[number] = lamp.widget
            if number >= 5:
                switch = self.item(grid, "switch", "", str(number))
                switch.grid(row=1, column=column, sticky=tk.S)
                self.stop_switches[number] = switch.widget

    # ------------------------------------------------------------ CM ADDRESS SELECT (live)

    def build_cm_address(self, frame: tk.Frame) -> None:
        line = tk.Frame(frame, background=PANEL_BG)
        line.pack(side=tk.TOP, pady=1)
        cells: dict[int, tk.Widget] = {}
        for bit in range(self.CM_BITS - 1, -1, -1):
            cell = self.item(line, "lamp", "", str(bit), command=lambda b=bit: self.toggle_bit(b))
            cell.pack(side=tk.LEFT, anchor=tk.S)
            cells[bit] = cell
            self.cm_lamps[bit] = cell.widget
        # Octal separators (6 | 5 4 3 | 2 1 0)
        for bit in (5, 2):
            self.gap_mark(line, cells[bit], up=True)
        clear = self.item(line, "lamp", "", "CLEAR", command=self.clear_address)
        clear.pack(side=tk.LEFT, anchor=tk.S, padx=(6, 0))

    def gap_mark(self, parent: tk.Misc, right_cell: tk.Widget, up: bool) -> None:
        """Octal separator drawn over the gap on the left of right_cell.

        It is placed over the gap, so it takes no space and the lamp pitch stays
        even. Up triangles sit low in the gap, down triangles high.
        """
        mark = tk.Label(parent, text="\u25b2" if up else "\u25bc", font=("Arial", 6),
                        foreground=INK, background=PANEL_BG, padx=0, pady=0, borderwidth=0)
        mark.place(in_=right_cell, relx=0.0, rely=0.70 if up else 0.28, anchor=tk.CENTER)
        mark.lift()

    # ------------------------------------------------------------ CENTRAL PROCESSOR REGISTER

    def build_cp_register(self, frame: tk.Frame) -> None:
        """Top row bits 31-16, bottom row bits 17-0 + CLEAR; 17 and 16 appear twice.

        One grid of equal columns: bottom bit b is in column 17-b, top bit b in
        column 33-b, so top 31 sits over bottom 15 and top 16 over bottom 0.
        """
        grid = tk.Frame(frame, background=PANEL_BG)
        grid.pack(side=tk.TOP, pady=1)
        cells: dict[tuple[str, int], tk.Widget] = {}
        for row, bits, column_of in (("top", range(31, 15, -1), lambda b: 33 - b),
                                     ("bottom", range(17, -1, -1), lambda b: 17 - b)):
            for bit in bits:
                cell = self.item(grid, "lamp", "", str(bit),
                                 command=lambda b=bit: self.toggle_register_bit(b))
                cell.grid(row=0 if row == "top" else 1, column=column_of(bit), sticky=tk.S)
                cells[(row, bit)] = cell
                self.cp_lamps.setdefault(bit, []).append(cell.widget)
        for column in range(18):
            grid.grid_columnconfigure(column, uniform="cp")
        clear = self.item(grid, "lamp", "", "CLEAR", command=self.clear_register)
        clear.grid(row=1, column=18, sticky=tk.S, padx=(4, 0))
        for row in ("top", "bottom"):
            for bit in CP_MARKS_UP[row]:
                self.gap_mark(grid, cells[(row, bit - 1)], up=True)
            for bit in CP_MARKS_DOWN[row]:
                self.gap_mark(grid, cells[(row, bit - 1)], up=False)

    def cp_value(self) -> int | None:
        """The value the Central Processor Register shows, or None (nothing lit)."""
        cpu = self.cpu_provider()
        if self.register_select == "P":
            return cpu.regs.p
        if self.register_select == "CM":
            return cpu.cmr_read(self.cm_address) & 0xFFFF_FFFF
        if self.register_select in CPU_REGISTERS:
            return getattr(cpu, CPU_REGISTERS[self.register_select][0])
        return None

    def toggle_register_bit(self, bit: int) -> None:
        """Pressing a Central Processor Register lamp flips that bit of the displayed
        register. Bits wider than the register (e.g. P is 18 bits) cannot be set."""
        cpu = self.cpu_provider()
        if self.register_select == "P":
            if bit >= 18:
                return  # P is 18 bits wide
            cpu.regs.p = (cpu.regs.p ^ (1 << bit)) & ADDRESS_MASK
        elif self.register_select == "CM":
            cpu.cmr_write(self.cm_address, cpu.cmr_read(self.cm_address) ^ (1 << bit))
        elif self.register_select in CPU_REGISTERS:
            attribute, width = CPU_REGISTERS[self.register_select]
            if bit >= width:
                return  # wider than the register
            setattr(cpu, attribute, getattr(cpu, attribute) ^ (1 << bit))
        else:
            return
        self.changed()

    def clear_register(self) -> None:
        """CLEAR: zero the register being displayed (P, or the CM-selected register)."""
        cpu = self.cpu_provider()
        if self.register_select == "P":
            cpu.jump(0)
        elif self.register_select == "CM":
            cpu.cmr_write(self.cm_address, 0)
        elif self.register_select in CPU_REGISTERS:
            setattr(cpu, CPU_REGISTERS[self.register_select][0], 0)
        else:
            return
        self.changed()

    # ------------------------------------------------------------ IND TEST

    def build_ind_test(self, frame: tk.Frame) -> None:
        """A white push-button: all lamps light while it is held down."""
        cell = self.item(frame, "lamp", "", "", lens="white",
                         on_press=lambda: self.lamp_test(True),
                         on_release=lambda: self.lamp_test(False))
        cell.pack(side=tk.TOP, pady=4)
        self.ind_test = cell.widget

    # ------------------------------------------------------------ REGISTER SELECT

    def build_register_select(self, frame: tk.Frame) -> None:
        for names in REGISTER_SELECT:
            line = tk.Frame(frame, background=PANEL_BG)
            line.pack(side=tk.TOP, pady=1)
            for name in names:
                cell = self.item(line, "lamp", "", name,
                                 command=lambda n=name: self.select_register(n))
                cell.pack(side=tk.LEFT, anchor=tk.S, padx=4)
                self.select_lamps[name] = cell.widget

    def select_register(self, name: str) -> None:
        """Mutually exclusive: lighting one register select button turns the others off."""
        self.register_select = name
        self.refresh()

    def toggle_bit(self, bit: int) -> None:
        self.cm_address ^= 1 << bit
        self.refresh()

    def clear_address(self) -> None:
        self.cm_address = 0
        self.refresh()

    # ------------------------------------------------------------ print area (screen)

    def build_screen(self, parent: tk.Frame) -> None:
        holder = tk.Frame(parent, background="#2a2a2a", padx=10, pady=10,
                          highlightthickness=1, highlightbackground=RULE)
        holder.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 4), pady=2)
        self.screen = tk.Text(holder, width=38, height=15, background=SCREEN_BG,
                              foreground=SCREEN_INK, font=("Consolas", 11), relief=tk.SUNKEN,
                              borderwidth=3, highlightthickness=0, cursor="arrow")
        self.screen.pack()
        self.screen.configure(state=tk.DISABLED)

    def screen_text(self) -> str:
        cpu = self.cpu_provider()
        address = self.cm_address
        value = cpu.cmr_read(address) & 0xFFFF_FFFF
        bits = format(address, f"0{self.CM_BITS}b")
        lines = [
            "CM ADDRESS SELECT",
            f"  address   {address:03o}  ({bits[0]} {bits[1:4]} {bits[4:]})",
            f"  register  {cmr_name(address)}",
            "",
            "CONTENTS",
            f"  octal     {value:011o}",
            f"  decimal   {to_int(value)}",
            f"  hex       {value:08X}",
            "",
            f"P {cpu.regs.p:06o}{'L' if cpu.lower else 'U'}   {cpu.mode.upper()}"
            f"   {'STOPPED' if cpu.halted else 'READY'}",
        ]
        shown = self.cp_value()
        lines += [
            "",
            f"REGISTER SELECT  {self.register_select}",
            f"  shows     {shown:011o}" if shown is not None else "  shows     (not available yet)",
        ]
        return "\n".join(lines)

    def refresh(self) -> None:
        for bit, lamp in self.cm_lamps.items():
            lamp.set(bool(self.cm_address >> bit & 1))
        for name, lamp in self.select_lamps.items():
            lamp.set(name == self.register_select)
        for mode, lamp in getattr(self, "mode_lamps", {}).items():
            lamp.set(mode == self.mode)
        self.refresh_sequence()
        self.refresh_console()
        value = self.cp_value()
        for bit, copies in self.cp_lamps.items():
            lit = value is not None and bool(value >> bit & 1)
            for lamp in copies:
                lamp.set(lit)
        text = self.screen_text()
        if text != getattr(self, "_shown", None):
            self._shown = text
            self.screen.configure(state=tk.NORMAL)
            self.screen.delete("1.0", tk.END)
            self.screen.insert("1.0", text)
            self.screen.configure(state=tk.DISABLED)


PANELS: dict[str, type[FrontPanel]] = {
    "maintenance": MaintenancePanel,
}


def open_panel(master: tk.Misc, cpu_provider: CpuProvider, name: str = "maintenance",
               on_change: Callable[[], None] | None = None,
               actions: dict | None = None) -> FrontPanel:
    return PANELS[name](master, cpu_provider, on_change, actions)


def main() -> None:
    """Standalone: a panel on a fresh CPU, with a few registers preset to look at."""
    root = tk.Tk()
    root.withdraw()
    cpu = CPU()
    for i in range(8):
        cpu.regs.a[i] = 0o1111111111 * (i + 1) & 0xFFFF_FFFF
        cpu.regs.s[i] = 0o100 * i
    panel = open_panel(root, lambda: cpu)
    panel.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
