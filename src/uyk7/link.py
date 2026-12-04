"""CYD panel link: mirror the maintenance panel onto the toy's CYD touch screens over Wi-Fi.

Each bay of the UYK-7 toy has a CYD (ESP32 + 2.8" touch screen) that draws the
maintenance panel. This module is the emulator's end of the link (protocol v1, see
docs/cyd_link.md): plain UDP, Python standard library only, no threads. The socket
is non-blocking and is polled from the Tk event loop with after(), so lamp reads
and button presses all happen on the Tk thread.

    CYD -> emulator, UDP port 47070: HELLO (once a second), EVENT (touch on a lamp / toggle)
    emulator -> CYD, UDP port 47071: STATE (lamps, toggles, flags; 20 Hz and on change)

The CYD positions are the toy's PCB designators: lamps D1-D169 (hw/led_pcb/led_matrix_map.csv)
and toggles S1-S22 (faceplate_toggles.csv). LAMP_MAP / TOGGLE_MAP below tie the 133 lamps
and 9 switches the emulator's panel has to those designators; every other position (the
power panel, the spare toggles) is left to the CYD to animate by itself, which STATE says
with its "driven" masks.
"""
from __future__ import annotations

import socket
import struct
import time
import tkinter as tk
from collections import Counter
from typing import Callable

from .widgets import Led, LampButton, ThreeWaySwitch, ToggleSwitch

PI_PORT = 47070          # the emulator listens here (HELLO, EVENT from the CYDs)
CYD_PORT = 47071         # each CYD listens here (STATE)
MAGIC = b"U7"
VERSION = 1
T_STATE, T_HELLO, T_EVENT = 1, 2, 3
EV_LAMP, EV_TOGGLE = 1, 2
TOG_DOWN, TOG_UP, TOG_MIDDLE = 0, 1, 2
F_POWER, F_RUN, F_LAMP_TEST = 1, 2, 4
N_LAMPS, N_TOGGLES = 169, 22
LAMP_BYTES = (N_LAMPS + 7) // 8                  # 22
TOG_BYTES = (2 * N_TOGGLES + 7) // 8             # 6
TOG_MASK_BYTES = (N_TOGGLES + 7) // 8            # 3
STATE_FMT = f"<2sBBBHH{LAMP_BYTES}s{LAMP_BYTES}s{TOG_BYTES}s{TOG_MASK_BYTES}sB"
STATE_LEN = struct.calcsize(STATE_FMT)           # 63
EVENT_FMT = "<2sBBBHBBB"
EVENT_LEN = struct.calcsize(EVENT_FMT)           # 10
HELLO_LEN = 5
POLL_MS = 20             # socket poll period
STATE_MS = 50            # STATE at least this often (20 Hz)
FORGET_S = 5.0           # drop a CYD that has sent nothing for this long


def _group(box: str, names: list[str], first_d: int) -> list[tuple[str, str, int]]:
    return [(box, name, first_d + i) for i, name in enumerate(names)]


# (panel box title, lamp name, PCB designator number). A name that appears more than once
# in the same box (CPU REGISTER 17 / 16, MODE RUN / STEP) is matched in panel order.
LAMP_MAP: list[tuple[str, str, int]] = [
    ("OVER TEMP", "", 1), ("ON LINE", "", 2), ("RUN", "", 3),
    *_group("FAULT", ["PWR", "PROGRAM", "HDW"], 4),
    ("", "MON CHAIN", 7),
    *_group("I/O CONTROLLER", ["17 37", "16 36"] + [f"{b} {b + 18}" for b in range(15, -1, -1)], 8),
    *_group("I/O TIMING", ["11", "21", "31", "41"], 26),
    *_group("REGISTER SELECT", ["CMP", "CMU", "CML", "DIRU", "DIRL", "SEL 2"], 30),
    *_group("CM ADDRESS SELECT/SELECT 2", ["5 CAR", "4 ILR", "3 CHAN", "2 CHAIN", "1 1", "0 0"], 36),
    *_group("I/O SEQUENCE CONTROL", ["REQ STORE", "BUFFER", "INST", "EXECUTE", "SCAN"], 42),
    *_group("MODE", ["RUN", "SEQ", "PHASE"], 47),
    *_group("CENTRAL PROCESSOR REGISTER", [str(b) for b in range(31, 15, -1)], 50),
    *_group("CENTRAL PROCESSOR REGISTER", [str(b) for b in range(17, -1, -1)], 66),
    *_group("REGISTER SELECT", ["D", "Q", "M", "U"], 84),
    *_group("REGISTER SELECT", ["Y", "R", "CM", "P"], 88),
    *_group("MAIN TIMING", ["11", "21", "31"], 92),
    *_group("ARITHMETIC SEQUENCE", ["KU1", "KL1", "KU2", "KL2", "KU3", "KL3", "KU4", "KL4",
                                    "AKU1", "AKU2", "AKU3", "AKU4"], 95),
    *_group("CM ADDRESS SELECT", ["6", "5", "4", "3", "2", "1", "0"], 107),
    ("BREAKPOINT", "STOP", 114),
    *_group("SEQUENCE CONTROL", ["INT", "I", "IA", "OP1", "OP2"], 115),
    *_group("STOP", ["4", "5", "6", "7"], 120),
    *_group("MODE", ["RUN", "STEP", "RUN", "STEP"], 124),     # BASIC RUN/STEP, UYK-7 RUN/STEP
    ("IND TEST", "", 163),
    ("I/O CONTROLLER", "CLEAR", 164),
    ("CM ADDRESS SELECT/SELECT 2", "CLEAR", 165),
    ("CENTRAL PROCESSOR REGISTER", "CLEAR", 166),
    ("CM ADDRESS SELECT", "CLEAR", 167),
    ("SEQUENCE CONTROL", "CLEAR", 168),
]

# (panel box title, switch name, toggle number S#). Chosen by place on the faceplate:
# JUMP 1-3 are the three toggles on the bottom-left row, STOP 5-7 the STOP ENABLES row,
# and the STOP / LSO START / MASTER CLEAR row ends the bottom line, as on the panel.
TOGGLE_MAP: list[tuple[str, str, int]] = [
    ("", "MAINT OP", 2),
    ("JUMP", "1", 15), ("JUMP", "2", 16), ("JUMP", "3", 17),
    ("STOP", "5", 12), ("STOP", "6", 13), ("STOP", "7", 14),
    ("", "STOP", 18), ("", "LSO START", 19), ("", "MASTER CLEAR", 20),
]


def box_title(widget: tk.Misc) -> str:
    """Title of the ruled box a panel widget sits in ('' for an untitled box)."""
    w = widget.master
    while w is not None:
        if isinstance(w, tk.Frame) and int(w.cget("highlightthickness") or 0) == 1:
            kids = w.winfo_children()
            return kids[0].cget("text") if kids and isinstance(kids[0], tk.Label) else ""
        w = w.master
    return ""


def panel_widgets(panel: tk.Misc) -> tuple[dict[int, tk.Misc], dict[int, tk.Misc]]:
    """Find the panel's lamps and switches and key them by D# and S#."""
    lamps: list[tk.Misc] = []
    switches: list[tk.Misc] = []

    def walk(w: tk.Misc) -> None:
        for c in w.winfo_children():
            if isinstance(c, (LampButton, Led)):
                lamps.append(c)
            elif isinstance(c, (ToggleSwitch, ThreeWaySwitch)):
                switches.append(c)
            walk(c)

    walk(panel)

    def match(widgets: list[tk.Misc], table: list[tuple[str, str, int]]) -> dict[int, tk.Misc]:
        found: dict[tuple[str, str], list[tk.Misc]] = {}
        for w in widgets:
            found.setdefault((box_title(w), getattr(w, "panel_name", "")), []).append(w)
        used: Counter = Counter()
        out: dict[int, tk.Misc] = {}
        for box, name, number in table:
            key = (box, name)
            seen = found.get(key, [])
            if used[key] < len(seen):
                out[number] = seen[used[key]]
                used[key] += 1
        return out

    return match(lamps, LAMP_MAP), match(switches, TOGGLE_MAP)


def _bits(numbers, size: int) -> bytearray:
    out = bytearray(size)
    for n in numbers:                              # D1 / S1 = bit 0 of byte 0
        out[(n - 1) // 8] |= 1 << ((n - 1) % 8)
    return out


def toggle_value(w: tk.Misc) -> int:
    if isinstance(w, ThreeWaySwitch):
        return {w.UP: TOG_UP, w.CENTER: TOG_MIDDLE, w.DOWN: TOG_DOWN}[w.position]
    return TOG_UP if w.on else TOG_DOWN


def pack_state(bay: int, seq: int, ack: int, lit: set[int], driven: set[int],
               toggles: dict[int, int], tog_driven: set[int], flags: int) -> bytes:
    tog = bytearray(TOG_BYTES)
    for s, v in toggles.items():
        bit = 2 * (s - 1)
        tog[bit // 8] |= (v & 3) << (bit % 8)
    return struct.pack(STATE_FMT, MAGIC, VERSION, T_STATE, bay, seq & 0xFFFF, ack & 0xFFFF,
                       bytes(_bits(lit, LAMP_BYTES)), bytes(_bits(driven, LAMP_BYTES)),
                       bytes(tog), bytes(_bits(tog_driven, TOG_MASK_BYTES)), flags)


def unpack_state(data: bytes) -> dict:
    """Decode a STATE packet (used by the tests and the fake-CYD tool)."""
    magic, ver, typ, bay, seq, ack, lamps, driven, tog, tdrv, flags = struct.unpack(STATE_FMT, data)
    on = lambda b, n: bool(b[(n - 1) // 8] >> ((n - 1) % 8) & 1)
    return {"bay": bay, "seq": seq, "ack": ack, "flags": flags,
            "lit": {n for n in range(1, N_LAMPS + 1) if on(lamps, n)},
            "driven": {n for n in range(1, N_LAMPS + 1) if on(driven, n)},
            "toggles": {s: tog[2 * (s - 1) // 8] >> (2 * (s - 1) % 8) & 3 for s in range(1, N_TOGGLES + 1)},
            "tog_driven": {s for s in range(1, N_TOGGLES + 1) if on(tdrv, s)}}


def pack_hello(bay: int) -> bytes:
    return MAGIC + bytes((VERSION, T_HELLO, bay))


def pack_event(bay: int, seq: int, kind: int, ident: int, value: int) -> bytes:
    return struct.pack(EVENT_FMT, MAGIC, VERSION, T_EVENT, bay, seq & 0xFFFF, kind, ident, value)


class Cyd:
    """One CYD the link has heard from."""

    def __init__(self, addr: tuple[str, int], bay: int) -> None:
        self.addr = addr
        self.bay = bay
        self.last_heard = time.monotonic()
        self.last_event: int | None = None     # seq of the last EVENT applied
        self.seq = 0                           # our STATE counter


class PanelLink:
    """The emulator end of the CYD link, driven by the Tk event loop.

    get_panel() returns the live MaintenancePanel (creating it hidden if needed), or None.
    """

    def __init__(self, root: tk.Misc, get_panel: Callable[[], tk.Misc | None],
                 port: int = PI_PORT, cyd_port: int = CYD_PORT,
                 log: Callable[[str], None] = print) -> None:
        self.root = root
        self.get_panel = get_panel
        self.cyd_port = cyd_port
        self.log = log
        self.cyds: dict[str, Cyd] = {}          # by IP address
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("0.0.0.0", port))
        self.sock.setblocking(False)
        self._panel = None
        self._lamps: dict[int, tk.Misc] = {}
        self._switches: dict[int, tk.Misc] = {}
        self._last_state: bytes | None = None
        self._last_sent = 0.0
        self._job = None
        self.log(f"CYD link: listening on UDP {port}, sending STATE to UDP {cyd_port}")
        self._job = self.root.after(POLL_MS, self._tick)

    def close(self) -> None:
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except tk.TclError:
                pass
            self._job = None
        self.sock.close()

    # -------------------------------------------------------------- panel bookkeeping
    def _bind_panel(self) -> tk.Misc | None:
        panel = self.get_panel()
        if panel is not self._panel:
            self._panel = panel
            if panel is None:
                self._lamps, self._switches = {}, {}
            else:
                self._lamps, self._switches = panel_widgets(panel)
                self.log(f"CYD link: panel bound, {len(self._lamps)} lamps, {len(self._switches)} switches")
        return panel

    def snapshot(self) -> tuple[set[int], dict[int, int], int]:
        """(lit lamps, toggle positions, flags) as the panel shows them now."""
        lit = {d for d, w in self._lamps.items() if w.lit or getattr(w, "test", False)}
        toggles = {s: toggle_value(w) for s, w in self._switches.items()}
        flags = F_POWER
        if 3 in self._lamps and self._lamps[3].lit:     # RUN lamp
            flags |= F_RUN
        if any(getattr(w, "test", False) for w in self._lamps.values()):
            flags |= F_LAMP_TEST
        return lit, toggles, flags

    # -------------------------------------------------------------- events from a CYD
    def apply_event(self, kind: int, ident: int, value: int) -> bool:
        """Do what a touch on the CYD means, as if the panel widget had been clicked."""
        if kind == EV_LAMP:
            w = self._lamps.get(ident)
            if not isinstance(w, LampButton):
                return False
            if value:
                w._press()
            else:
                w._release()
            return True
        if kind == EV_TOGGLE:
            w = self._switches.get(ident)
            if isinstance(w, ThreeWaySwitch):
                if value == TOG_DOWN:
                    w.push_down()
                elif value == TOG_UP and w.position != w.UP:
                    w.push_up()
                elif value == TOG_MIDDLE and w.position == w.UP:
                    w.push_up()                  # from UP, the top half releases the latch
                return True
            if isinstance(w, ToggleSwitch):
                if w.on != (value == TOG_UP):
                    w._click()                   # flips it and runs its command
                return True
        return False

    def _receive(self) -> None:
        while True:
            try:
                data, addr = self.sock.recvfrom(512)
            except (BlockingIOError, InterruptedError):
                return
            except OSError:                      # e.g. Windows ICMP port unreachable
                continue
            if len(data) < HELLO_LEN or data[:2] != MAGIC or data[2] != VERSION:
                continue
            typ, bay = data[3], data[4]
            ip = addr[0]
            cyd = self.cyds.get(ip)
            if cyd is None or cyd.bay != bay:
                cyd = self.cyds[ip] = Cyd((ip, self.cyd_port), bay)
                self.log(f"CYD link: bay {bay} at {ip}")
                self._last_state = None          # send it a STATE at once
            cyd.last_heard = time.monotonic()
            if typ == T_EVENT and len(data) >= EVENT_LEN:
                _, _, _, _, seq, kind, ident, value = struct.unpack(EVENT_FMT, data[:EVENT_LEN])
                if seq != cyd.last_event:        # resends carry the same seq: apply once
                    cyd.last_event = seq
                    if self._panel is not None and not self.apply_event(kind, ident, value):
                        self.log(f"CYD link: bay {bay} event kind {kind} id {ident} not on the panel")
                    self._last_state = None      # answer with a STATE (carries the ack) now

    def _send_states(self) -> None:
        now = time.monotonic()
        for ip in [ip for ip, c in self.cyds.items() if now - c.last_heard > FORGET_S]:
            self.log(f"CYD link: bay {self.cyds[ip].bay} at {ip} went quiet")
            del self.cyds[ip]
        if not self.cyds:
            return
        lit, toggles, flags = self.snapshot()
        body = (frozenset(lit), tuple(sorted(toggles.items())), flags)
        if body == self._last_state and now - self._last_sent < STATE_MS / 1000:
            return
        self._last_state, self._last_sent = body, now
        driven, tog_driven = set(self._lamps), set(self._switches)
        for c in self.cyds.values():
            c.seq = (c.seq + 1) & 0xFFFF
            pkt = pack_state(c.bay, c.seq, c.last_event or 0, lit, driven, toggles, tog_driven, flags)
            try:
                self.sock.sendto(pkt, c.addr)
            except OSError as e:
                self.log(f"CYD link: send to {c.addr[0]} failed: {e}")

    def _tick(self) -> None:
        self._job = None
        try:
            self._bind_panel()
            self._receive()
            self._send_states()
        except tk.TclError:                      # panel destroyed mid-tick: rebind next time
            self._panel = None
        finally:
            try:
                self._job = self.root.after(POLL_MS, self._tick)
            except tk.TclError:
                pass
