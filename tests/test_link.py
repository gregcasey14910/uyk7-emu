import socket
import time
import tkinter as tk

import pytest

from uyk7 import link as L
from uyk7.cpu import CPU
from uyk7.panel import open_panel
from uyk7.widgets import LampButton, Led, ThreeWaySwitch, ToggleSwitch


@pytest.fixture(scope="module")
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    yield root
    root.destroy()


@pytest.fixture
def panel(tk_root):
    cpu = CPU()
    window = open_panel(tk_root, lambda: cpu)
    window.withdraw()
    yield window, cpu
    window.close()


def test_every_panel_lamp_and_switch_has_a_place(panel):
    window, _ = panel
    lamps, switches = L.panel_widgets(window)
    all_lamps = [w for w in _walk(window) if isinstance(w, (LampButton, Led))]
    all_switches = [w for w in _walk(window) if isinstance(w, (ToggleSwitch, ThreeWaySwitch))]
    assert len(lamps) == len(all_lamps) == 133
    assert len(set(map(id, lamps.values()))) == 133          # no widget used twice
    assert len(switches) == len(all_switches) == 10
    # the 14 power-panel lamps (D128-D141) are the only lamp positions the emulator lacks
    assert set(range(1, 170)) - set(lamps) - set(range(142, 163)) - {169} == set(range(128, 142))
    assert {d for d in lamps if 142 <= d <= 162 or d == 169} == set()


def _walk(w):
    for c in w.winfo_children():
        yield c
        yield from _walk(c)


def test_state_round_trip():
    pkt = L.pack_state(2, 7, 5, {1, 8, 169}, {1, 2, 8, 169}, {2: 1, 19: 2, 22: 1}, {2, 19}, 3)
    assert len(pkt) == L.STATE_LEN == 63
    s = L.unpack_state(pkt)
    assert (s["bay"], s["seq"], s["ack"], s["flags"]) == (2, 7, 5, 3)
    assert s["lit"] == {1, 8, 169} and s["driven"] == {1, 2, 8, 169}
    assert s["toggles"][2] == 1 and s["toggles"][19] == 2 and s["toggles"][22] == 1 and s["toggles"][1] == 0
    assert s["tog_driven"] == {2, 19}
    # byte offsets as in docs/cyd_link.md: lamps 9, driven 31, toggles 53, toggle mask 59, flags 62
    assert pkt[9] == 0b1000_0001 and pkt[31] == 0b1000_0011     # D1 = bit 0, D8 = bit 7
    assert pkt[53] == 0b0000_0100 and pkt[59] == 0b0000_0010 and pkt[62] == 3


def test_link_over_loopback(tk_root, panel):
    window, cpu = panel
    cyd = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    cyd.bind(("127.0.0.1", 0))
    cyd.settimeout(0.05)
    link = L.PanelLink(tk_root, lambda: window, port=0, cyd_port=cyd.getsockname()[1],
                       log=lambda _m: None)
    pi = ("127.0.0.1", link.sock.getsockname()[1])

    def pump_until(pred, seconds=2.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            tk_root.update()
            try:
                data, _ = cyd.recvfrom(512)
            except socket.timeout:
                continue
            state = L.unpack_state(data)
            if pred(state):
                return state
        raise AssertionError("no matching STATE")

    try:
        cyd.sendto(L.pack_hello(1), pi)
        s = pump_until(lambda s: True)
        assert s["bay"] == 1 and len(s["driven"]) == 133 and s["flags"] & L.F_POWER
        assert 141 not in s["driven"] and s["tog_driven"] == {2, 12, 13, 14, 15, 16, 17, 18, 19, 20}

        # touch REGISTER SELECT "P" (D91): press then release, as a finger does
        cyd.sendto(L.pack_event(1, 1, L.EV_LAMP, 91, 1), pi)
        cyd.sendto(L.pack_event(1, 2, L.EV_LAMP, 91, 0), pi)
        s = pump_until(lambda s: s["ack"] == 2 and 91 in s["lit"])
        assert 84 not in s["lit"]                                # radio group: only P lit

        # a resent EVENT (same seq) is applied once only: STOP 5 toggle (S12) up
        for _ in range(3):
            cyd.sendto(L.pack_event(1, 3, L.EV_TOGGLE, 12, L.TOG_UP), pi)
        s = pump_until(lambda s: s["ack"] == 3 and s["toggles"][12] == L.TOG_UP)
        assert 5 in cpu.switches

        # LSO START (S19) latched up, then back to the middle
        cyd.sendto(L.pack_event(1, 4, L.EV_TOGGLE, 19, L.TOG_UP), pi)
        pump_until(lambda s: s["toggles"][19] == L.TOG_UP)
        cyd.sendto(L.pack_event(1, 5, L.EV_TOGGLE, 19, L.TOG_MIDDLE), pi)
        pump_until(lambda s: s["toggles"][19] == L.TOG_MIDDLE)
    finally:
        link.close()
        cyd.close()
