import tkinter as tk

import pytest

from uyk7.cpu import CPU, cmr_name
from uyk7.panel import PANELS, MaintenancePanel, open_panel


@pytest.mark.parametrize(("address", "name"), [
    (0o03, "A3 accumulator (task)"), (0o13, "B3 index (task)"), (0o23, "S3 base (task)"),
    (0o74, "active status register (ASR)"), (0o105, "A5 accumulator (interrupt)"),
    (0o110, "CP monitor clock"), (0o146, "class II DSW interrupt status code"),
    (0o163, "SPR3 storage protection"), (0o177, "SIR7 segment identification"),
    (0o45, "unassigned (not usable)"),
])
def test_cmr_names(address, name):
    assert cmr_name(address) == name


@pytest.fixture(scope="module")
def tk_root():
    """One Tk application for all panel tests (repeated Tk() start-ups are flaky on Windows)."""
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
    yield window, cpu
    window.close()


def test_panel_registry():
    assert PANELS["maintenance"] is MaintenancePanel


def test_cm_address_buttons_toggle_bits_and_light_lamps(panel):
    window, cpu = panel
    cpu.regs.s[3] = 0o123
    for bit in (4, 1, 0):
        window.toggle_bit(bit)
    assert window.cm_address == 0o23
    assert [window.cm_lamps[b].lit for b in range(6, -1, -1)] == [False, False, True, False,
                                                                     False, True, True]
    text = window.screen.get("1.0", tk.END)
    assert "023" in text and "S3 base (task)" in text and "00000000123" in text
    window.toggle_bit(1)                       # press again: bit off
    assert window.cm_address == 0o21


def test_clear_and_live_update(panel):
    window, cpu = panel
    window.toggle_bit(6)
    window.toggle_bit(2)                       # 104 = A4 interrupt
    cpu.interrupt_regs.a[4] = 0o777
    window.refresh()                           # what the 100 ms timer does
    assert "A4 accumulator (interrupt)" in window.screen.get("1.0", tk.END)
    assert "00000000777" in window.screen.get("1.0", tk.END)
    window.clear_address()
    assert window.cm_address == 0 and not any(lamp.lit for lamp in window.cm_lamps.values())
    assert "A0 accumulator (task)" in window.screen.get("1.0", tk.END)


def lit_bits(window):
    """{bit: [lit, ...]} for every Central Processor Register lamp copy."""
    return {bit: [lamp.lit for lamp in copies] for bit, copies in window.cp_lamps.items()}


def test_register_select_starts_on_p_and_is_mutually_exclusive(panel):
    window, _ = panel
    assert window.register_select == "P"
    assert [n for n, lamp in window.select_lamps.items() if lamp.lit] == ["P"]
    for name in ("CM", "D", "Q", "M", "U", "Y", "R", "P"):
        window.select_register(name)
        assert [n for n, lamp in window.select_lamps.items() if lamp.lit] == [name]


def test_cp_register_shows_p_with_bits_16_17_duplicated(panel):
    window, cpu = panel
    cpu.regs.p = 0o600005                      # bits 17, 16, 2, 0
    window.refresh()
    bits = lit_bits(window)
    assert len(window.cp_lamps[17]) == 2 and len(window.cp_lamps[16]) == 2
    assert bits[17] == [True, True] and bits[16] == [True, True]
    assert [b for b, copies in bits.items() if any(copies)] == [17, 16, 2, 0]


def test_cp_register_shows_cm_selected_register(panel):
    window, cpu = panel
    cpu.regs.a[5] = 0x8000_0001                # A5: bits 31 and 0
    for bit in (2, 0):
        window.toggle_bit(bit)                 # CM address 005
    window.select_register("CM")
    assert [b for b, copies in lit_bits(window).items() if any(copies)] == [31, 0]
    assert "20000000001" in window.screen.get("1.0", tk.END)


def test_other_register_selects_show_nothing(panel):
    window, cpu = panel
    cpu.regs.p = 0o777
    for name in ("D", "Q", "M", "U", "Y", "R"):
        window.select_register(name)
        assert not any(any(copies) for copies in lit_bits(window).values())


def test_cp_register_top_row_alignment(panel):
    window, _ = panel
    def column(lamp):
        return int(lamp.master.grid_info()["column"])
    top = {b: column(copies[0]) for b, copies in window.cp_lamps.items() if b >= 16}
    bottom = {b: column(copies[-1]) for b, copies in window.cp_lamps.items() if b <= 17}
    assert top[31] == bottom[15] and top[16] == bottom[0]


def test_clear_zeroes_the_displayed_register(panel):
    window, cpu = panel
    changes = []
    window.on_change = lambda: changes.append(1)
    cpu.regs.p = 0o1234
    window.clear_register()                    # register select P
    assert cpu.regs.p == 0 and changes == [1]
    cpu.regs.s[3] = 0o555
    for bit in (4, 1, 0):
        window.toggle_bit(bit)                 # CM 023 = S3
    window.select_register("CM")
    window.clear_register()
    assert cpu.regs.s[3] == 0
    cpu.regs.a[0] = 7
    window.select_register("D")
    window.clear_register()                    # nothing displayed: nothing cleared
    assert cpu.regs.a[0] == 7 and changes == [1, 1]


def test_ind_test_lights_every_lamp_without_changing_registers(panel):
    window, cpu = panel
    cpu.regs.p = 0o5
    cpu.regs.a[1] = 0o77
    window.refresh()
    before = [lamp.lit for lamp in window.all_lamps]
    state = (cpu.regs.p, list(cpu.regs.a), window.cm_address, window.register_select)
    window.ind_test._press()                   # hold IND TEST
    assert all(lamp._shown in (True, (True, False), (True, True)) for lamp in window.all_lamps)
    assert len(window.all_lamps) == 133        # every dummy and live lamp on the panel
    window.refresh()                           # the live timer keeps running
    assert all(lamp.test for lamp in window.all_lamps)
    window.ind_test._release()
    assert [lamp.lit for lamp in window.all_lamps] == before
    assert not any(lamp.test for lamp in window.all_lamps)
    assert (cpu.regs.p, list(cpu.regs.a), window.cm_address, window.register_select) == state


def test_pressing_cp_register_lamps_changes_the_displayed_register(panel):
    window, cpu = panel
    changes = []
    window.on_change = lambda: changes.append(1)
    cpu.regs.p = 0
    window.cp_lamps[3][0].command()            # press bit 3 with P selected
    assert cpu.regs.p == 0o10
    window.cp_lamps[17][0].command()           # top-row copy of 17
    window.cp_lamps[17][1].command()           # bottom-row copy: same bit, toggles back
    assert cpu.regs.p == 0o10
    window.cp_lamps[16][1].command()
    assert cpu.regs.p == 0o200010
    assert window.cp_lamps[16][0].lit and window.cp_lamps[16][1].lit
    window.cp_lamps[31][0].command()           # P is 18 bits: no bit 31
    assert cpu.regs.p == 0o200010
    window.cp_lamps[3][0].command()            # press again: bit off
    assert cpu.regs.p == 0o200000

    for bit in (2, 1):
        window.toggle_bit(bit)                 # CM 006 = A6
    window.select_register("CM")
    window.cp_lamps[31][0].command()
    window.cp_lamps[0][0].command()
    assert cpu.regs.a[6] == 0x8000_0001
    assert "20000000001" in window.screen.get("1.0", tk.END)

    window.select_register("Q")                # nothing displayed: nothing changes
    window.cp_lamps[5][0].command()
    assert cpu.regs.a[6] == 0x8000_0001 and cpu.regs.p == 0o200000
    assert len(changes) == 7
