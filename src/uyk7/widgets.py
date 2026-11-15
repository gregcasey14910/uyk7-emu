"""Drawn console widgets shared by the CPU window and the front panels."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable


def default_background(widget: tk.Misc) -> str:
    try:
        return widget.cget("background")
    except tk.TclError:
        return ttk.Style(widget).lookup("TLabelframe", "background") or "#f0f0f0"


class ToggleSwitch(tk.Canvas):
    """A bat-handle toggle switch: lever down = OFF (default), click to flip."""

    WIDTH, HEIGHT = 40, 58

    def __init__(self, parent: tk.Misc, command: Callable[[bool], None] | None = None,
                 background: str | None = None, show_text: bool = True,
                 plate: str = "#2b2b2b") -> None:
        super().__init__(parent, width=self.WIDTH, height=self.HEIGHT,
                         highlightthickness=0, cursor="hand2",
                         background=background or default_background(parent))
        self.on = False
        self._command = command
        self._show_text = show_text
        self._plate = plate
        self.bind("<Button-1>", self._click)
        self._draw()

    def _click(self, _event=None) -> None:
        self.set(not self.on)
        if self._command:
            self._command(self.on)

    def set(self, on: bool) -> None:
        self.on = on
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        cx, cy = self.WIDTH // 2, 26
        self.create_rectangle(cx - 12, cy - 18, cx + 12, cy + 18, fill=self._plate,
                              outline="#111111", width=2)
        self.create_oval(cx - 7, cy - 7, cx + 7, cy + 7, fill="#9a9a9a", outline="#555555")
        tip_y = cy - 16 if self.on else cy + 16
        self.create_line(cx, cy, cx, tip_y, width=5, fill="#d8d8d8", capstyle=tk.ROUND)
        self.create_oval(cx - 4, tip_y - 4, cx + 4, tip_y + 4, fill="#f2f2f2", outline="#777777")
        if self._show_text:
            self.create_text(cx, self.HEIGHT - 5, text="ON" if self.on else "OFF",
                             font=("TkDefaultFont", 7, "bold"),
                             fill="#0a7a0a" if self.on else "#555555")


LED_COLORS = {          # (lit, unlit)
    "red": ("#ff2020", "#4a1414"),
    "green": ("#30e040", "#123a16"),
    "white": ("#fffbe6", "#8c8c8c"),
    "amber": ("#ffb020", "#4a3210"),
}


class Led(tk.Canvas):
    """An indicator lamp (no button).

    ``set(lit)`` shows the real state; ``set_test(True)`` (lamp test) lights it
    regardless, without changing the real state.
    """

    SIZE = 20

    def __init__(self, parent: tk.Misc, color: str = "red", size: int | None = None,
                 background: str | None = None) -> None:
        self.size = size or self.SIZE
        super().__init__(parent, width=self.size, height=self.size, highlightthickness=0,
                         background=background or default_background(parent))
        self.lit_color, self.dark_color = LED_COLORS[color]
        self.lit = False
        self.test = False
        self._shown: bool | None = None
        self._draw()

    def set(self, lit: bool) -> None:
        self.lit = lit
        self._draw()

    def set_test(self, on: bool) -> None:
        self.test = on
        self._draw()

    def _draw(self) -> None:
        shown = self.lit or self.test
        if shown == self._shown:
            return
        self._shown = shown
        self.delete("all")
        s = self.size
        self.create_oval(2, 2, s - 2, s - 2, fill=self.lit_color if shown else self.dark_color,
                         outline="#220000", width=2)
        if shown:
            self.create_oval(s * 0.3, s * 0.25, s * 0.5, s * 0.45, fill="#ffffff", outline="")


# Lamp-button lens colours: lit (glow, lens) and unlit lens.
LENS_COLORS = {
    "amber": ("#ff9a00", "#ffbe3c", "#e9e9e6"),
    "white": ("#fffdf0", "#ffffff", "#e9e9e6"),
}


class LampButton(tk.Canvas):
    """An illuminated push-button: chrome bezel, lens lit (amber) when its bit is set.

    command      called on click (release); without it the button is a dummy
    on_press / on_release   momentary actions (e.g. IND TEST)
    set_test()   lamp test: show lit without changing the real state
    """

    SIZE = 30

    def __init__(self, parent: tk.Misc, command: Callable[[], None] | None = None,
                 size: int | None = None, background: str = "#111111", lens: str = "amber",
                 on_press: Callable[[], None] | None = None,
                 on_release: Callable[[], None] | None = None) -> None:
        self.size = size or self.SIZE
        live = command or on_press or on_release
        super().__init__(parent, width=self.size, height=self.size, highlightthickness=0,
                         background=background, cursor="hand2" if live else "arrow")
        self.command = command
        self.on_press = on_press
        self.on_release = on_release
        self.glow, self.lens_lit, self.lens_dark = LENS_COLORS[lens]
        self.lit = False
        self.test = False
        self._pressed = False
        self._shown: tuple[bool, bool] | None = None
        if live:
            self.bind("<ButtonPress-1>", self._press)
            self.bind("<ButtonRelease-1>", self._release)
        self._draw()

    def _press(self, _event=None) -> None:
        self._pressed = True
        self._draw()
        if self.on_press:
            self.on_press()

    def _release(self, _event=None) -> None:
        self._pressed = False
        self._draw()
        if self.on_release:
            self.on_release()
        if self.command:
            self.command()

    def set(self, lit: bool) -> None:
        self.lit = lit
        self._draw()

    def set_test(self, on: bool) -> None:
        self.test = on
        self._draw()

    def _draw(self) -> None:
        shown = self.lit or self.test
        if (shown, self._pressed) == self._shown:
            return
        self._shown = (shown, self._pressed)
        self.delete("all")
        s = self.size
        inset = 3 if self._pressed else 2
        self.create_oval(1, 1, s - 1, s - 1, fill="#6e6e6e", outline="#2a2a2a")     # bezel
        self.create_oval(inset + 2, inset + 2, s - inset - 2, s - inset - 2,
                         fill="#cfcfcf", outline="#8a8a8a")                          # chrome
        if shown:
            self.create_oval(5, 5, s - 5, s - 5, fill=self.glow, outline="")        # glow
        self.create_oval(inset + 6, inset + 6, s - inset - 6, s - inset - 6,
                         fill=self.lens_lit if shown else self.lens_dark, outline="#b5b5b0")
        self.create_arc(inset + 7, inset + 7, s - inset - 9, s - inset - 9, start=100,
                        extent=80, style=tk.ARC, outline="#ffffff", width=2)


class Jack(tk.Canvas):
    """A blank panel hole / unused jack."""

    def __init__(self, parent: tk.Misc, size: int = 22, background: str = "#111111") -> None:
        super().__init__(parent, width=size, height=size, highlightthickness=0,
                         background=background)
        self.create_oval(3, 3, size - 3, size - 3, fill="#000000", outline="#3a3a3a", width=2)
