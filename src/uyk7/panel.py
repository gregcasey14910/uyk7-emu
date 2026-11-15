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
from .widgets import Jack, LampButton, Led, ToggleSwitch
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

CpuProvider = Callable[[], CPU]

# Item: (kind, label above, label below). Kinds: lamp, red, green, white,
# switch, jack, mark (an octal-group triangle).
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

LOWER_LAYOUT: list[list[tuple[str, list[list[Item]]]]] = [
    [
        ("BREAKPOINT", [[("lamp", "", "STOP"), ("jack", "PROGRAM", "MANUAL")]]),
        ("DISCONNECT", [[("jack", "", "B7"), ("jack", "", "P"), ("jack", "TEST", "")]]),
        ("SEQUENCE CONTROL", [lamps("INT", "I", "IA", "OP1", "OP2", "CLEAR")]),
    ],
    [
        ("BOOTSTRAP", [[("jack", "1  0  2", ""), ("jack", "AUTO REC", "MANUAL")]]),
        ("STOP", [lamps("4", "5", "6", "7")]),
        ("MODE", [lamps("RUN", "INST", "SEQ", "PHASE")]),
    ],
    [
        ("JUMP", [[("switch", "", "1"), ("switch", "", "2"), ("switch", "", "3")]]),
        ("STOP", [[("switch", "", "5"), ("switch", "", "6"), ("switch", "", "7")]]),
        ("", [[("jack", "LSO", "CONTROL"), ("switch", "", "STOP"), ("switch", "LSO", "START"),
               ("switch", "MASTER", "CLEAR")]]),
    ],
]


class FrontPanel(tk.Toplevel):
    """Base class for a front panel window bound to a CPU (via a provider)."""

    title_text = "AN/UYK-7 Panel"

    def __init__(self, master: tk.Misc, cpu_provider: CpuProvider,
                 on_change: Callable[[], None] | None = None) -> None:
        super().__init__(master, background=PANEL_BG)
        self.cpu_provider = cpu_provider
        self.on_change = on_change      # called after the panel changes CPU state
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
        self.destroy()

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

    def box(self, parent: tk.Misc, title: str) -> tk.Frame:
        frame = tk.Frame(parent, background=PANEL_BG, highlightthickness=1,
                         highlightbackground=RULE, highlightcolor=RULE, padx=6, pady=2)
        if title:
            tk.Label(frame, text=title, font=TITLE_FONT, foreground=INK,
                     background=PANEL_BG).pack(side=tk.TOP)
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
        elif kind == "jack":
            widget = Jack(cell, background=PANEL_BG)
        else:  # mark
            widget = tk.Label(cell, text="▲", font=("Arial", 7), foreground=INK,
                              background=PANEL_BG)
        widget.pack(side=tk.TOP, padx=3)
        self.label(cell, below).pack(side=tk.TOP)
        cell.widget = widget  # type: ignore[attr-defined]
        return cell

    def fill_box(self, frame: tk.Frame, rows: list[list[Item]]) -> None:
        for items in rows:
            line = tk.Frame(frame, background=PANEL_BG)
            line.pack(side=tk.TOP, pady=1)
            for kind, above, below in items:
                self.item(line, kind, above, below).pack(side=tk.LEFT, anchor=tk.S)


# Central Processor Register octal marks, from the photo: (row, bit to the LEFT of the gap).
# "up" = triangle pointing up, low in the gap; "down" = pointing down, high in the gap.
CP_MARKS_UP = {"top": (30, 27, 24, 21, 18), "bottom": (15, 12, 9, 6, 3)}
CP_MARKS_DOWN = {"top": (29, 26, 23, 20, 17), "bottom": (16, 13)}
REGISTER_SELECT = (("D", "Q", "M", "U"), ("Y", "R", "CM", "P"))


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
                    self.fill_box(frame, rows)

        lower = tk.Frame(body, background=PANEL_BG)
        lower.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.build_screen(lower)
        right = tk.Frame(lower, background=PANEL_BG)
        right.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        for row in LOWER_LAYOUT:
            line = tk.Frame(right, background=PANEL_BG)
            line.pack(side=tk.TOP, fill=tk.X)
            for title, rows in row:
                frame = self.box(line, title)
                frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
                self.fill_box(frame, rows)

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
        return None   # D, Q, M, U, Y, R: not available yet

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
        else:
            return      # D, Q, M, U, Y, R are not available yet
        self.changed()

    def clear_register(self) -> None:
        """CLEAR: zero the register being displayed (P, or the CM-selected register)."""
        cpu = self.cpu_provider()
        if self.register_select == "P":
            cpu.jump(0)
        elif self.register_select == "CM":
            cpu.cmr_write(self.cm_address, 0)
        else:
            return      # D, Q, M, U, Y, R are not available yet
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
               on_change: Callable[[], None] | None = None) -> FrontPanel:
    return PANELS[name](master, cpu_provider, on_change)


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
