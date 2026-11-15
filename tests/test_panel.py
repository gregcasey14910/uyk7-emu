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


def test_every_register_select_shows_its_register(panel):
    window, cpu = panel
    cpu.regs.p = 0o777
    cpu.u, cpu.d, cpu.q, cpu.m, cpu.y, cpu.r = 1 << 31, 1 << 30, 1 << 29, 1 << 17, 1 << 16, 1 << 15
    for name, bit in (("U", 31), ("D", 30), ("Q", 29), ("M", 17), ("Y", 16), ("R", 15)):
        window.select_register(name)
        assert [b for b, copies in lit_bits(window).items() if any(copies)] == [bit]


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
    cpu.d = 0o777
    window.select_register("D")
    window.clear_register()                    # D displayed: D cleared, A0 untouched
    assert cpu.d == 0 and cpu.regs.a[0] == 7 and changes == [1, 1, 1]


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

    window.select_register("Q")                # Q displayed: Q's bit changes, nothing else
    cpu.q = 0
    window.cp_lamps[5][0].command()
    assert cpu.q == 0o40
    assert cpu.regs.a[6] == 0x8000_0001 and cpu.regs.p == 0o200000
    window.select_register("R")                # R is 16 bits: no bit 20
    window.cp_lamps[20][0].command()
    assert cpu.r == 0
    assert len(changes) == 8


def test_speed_knob_sweep_and_clicks(tk_root):
    from uyk7.widgets import Knob
    seen = []
    knob = Knob(tk_root, value=100, command=seen.append)
    assert knob.angle() == 210                 # 7:00 = MAX
    knob.set(50)
    assert knob.angle() == 0                   # 12:00
    knob.set(0)
    assert knob.angle() == 150                 # 5:00 = MIN
    knob.step(up=False)
    assert knob.value == 0                     # no lower than 0 %
    for _ in range(12):
        knob.step(up=True)
    assert knob.value == 100 and seen[-1] == 100
    knob.destroy()


def test_knob_paces_arithmetic_sequence_chaser(panel):
    window, _ = panel
    assert len(window.arith_lamps) == 12 and window.speed_knob.value == 50
    assert [lamp.lit for lamp in window.arith_lamps].count(True) == 1
    window.chase_step()
    assert window.arith_lamps[1].lit and not window.arith_lamps[0].lit
    for _ in range(11):
        window.chase_step()
    assert window.chase_index == 0             # wraps round
    assert window.chase_interval_ms(10) == 1000 and window.chase_interval_ms(100) == 50
    assert window.chase_interval_ms(0) is None
    window.speed_knob.set(0)                   # 0 %: stopped
    assert window._chase_job is None
    window.speed_knob.step(up=True)
    assert window._chase_job is not None


def test_mode_buttons_are_radio_buttons(panel):
    window, _ = panel
    lit = lambda: [m for m, lamp in window.mode_lamps.items() if lamp.lit]
    assert list(window.mode_lamps) == [("BASIC", "RUN"), ("BASIC", "STEP"),
                                       ("UYK-7", "RUN"), ("UYK-7", "STEP")]
    assert lit() == [("BASIC", "RUN")]
    for mode in window.mode_lamps:
        window.mode_lamps[mode].command()
        assert lit() == [mode] and window.mode == mode


def test_lso_start_three_way_switch(tk_root):
    from uyk7.widgets import ThreeWaySwitch
    fired, latch = [], []
    switch = ThreeWaySwitch(tk_root, on_momentary=lambda: fired.append(switch.position),
                            on_latch=latch.append)
    assert switch.position == "center"
    switch.push_down()                         # momentary: down while it fires ...
    assert fired == ["down"] and switch.position == "down"
    switch._spring_back()                      # ... then springs back by itself
    assert switch.position == "center"
    switch.push_up()                           # top: latches up
    assert switch.position == "up" and latch == [True]
    switch.push_up()                           # top again: back to center
    assert switch.position == "center" and latch == [True, False]
    switch.destroy()


def test_lso_start_does_what_mode_selects(tk_root):
    cpu = CPU()
    calls = []
    actions = {mode: (lambda m=mode: calls.append(m)) for mode in
               [("BASIC", "RUN"), ("BASIC", "STEP"), ("UYK-7", "RUN"), ("UYK-7", "STEP")]}
    window = open_panel(tk_root, lambda: cpu, actions=actions)
    try:
        window.lso_start.push_down()           # bring-up MODE: BASIC RUN
        window.lso_start._spring_back()
        window.select_mode(("UYK-7", "STEP"))
        assert calls == [("BASIC", "RUN")]     # MODE alone does nothing
        window.lso_start.push_down()
        window.lso_start._spring_back()
        window.lso_start.push_up()             # latching up: not a start
        assert calls == [("BASIC", "RUN"), ("UYK-7", "STEP")]
    finally:
        window.close()


def test_stop_and_master_clear_are_momentary_only(tk_root):
    cpu = CPU()
    calls = []
    actions = {"STOP": lambda basic: calls.append(("STOP", basic)),
               "MASTER CLEAR": lambda: calls.append("CLEAR")}
    window = open_panel(tk_root, lambda: cpu, actions=actions)
    try:
        for switch in (window.stop_switch, window.master_clear_switch):
            assert not switch.latching and switch.position == "center"
            switch.push_up()                   # the top does nothing
            assert switch.position == "center"
        window.stop_switch.push_down()         # MODE BASIC RUN: stop at the line end
        assert window.stop_switch.position == "down"
        window.stop_switch._spring_back()      # springs back to the middle by itself
        assert window.stop_switch.position == "center"
        window.select_mode(("UYK-7", "RUN"))
        window.stop_switch.push_down()         # UYK-7 mode: stop after the instruction
        window.master_clear_switch.push_down()
        assert calls == [("STOP", True), ("STOP", False), "CLEAR"]
    finally:
        window.close()


def test_main_timing_sequences_i1_i2_i3_per_instruction(panel):
    window, cpu = panel
    lit = lambda: [lamp.lit for lamp in window.timing_lamps]
    window.timing_tick()
    assert lit() == [False, False, False]      # idle
    cpu.cycles += 1                            # one instruction (a step, any mode)
    shown = []
    for _ in range(4):
        window.timing_tick()
        shown.append(lit())
    assert shown == [[True, False, False], [False, True, False], [False, False, True],
                     [False, False, False]]
    cpu.cycles += 100_000                      # a run: a short backlog, then idle
    shown = []
    for _ in range(3 * window.TIMING_BACKLOG + 1):
        window.timing_tick()
        shown.append(lit().index(True) if any(lit()) else None)
    assert shown == [0, 1, 2] * window.TIMING_BACKLOG + [None]
    cpu.cycles = 0                             # MASTER CLEAR resets the count
    window.timing_tick()
    assert lit() == [False, False, False]


def test_sequence_control_shows_instruction_number_within_basic_line(tk_root):
    cpu = CPU()
    count = [0]
    window = open_panel(tk_root, lambda: cpu, actions={"LINE COUNT": lambda: count[0]})
    try:
        lit = lambda: [i for i, lamp in enumerate(window.sequence_lamps) if lamp.lit]
        window.refresh()
        assert lit() == []                     # no BASIC line yet
        for n, expected in [(1, 0), (2, 1), (6, 5), (7, 0), (8, 1), (13, 0)]:
            count[0] = n
            window.refresh()
            assert lit() == [expected]         # INT I IA OP1 OP2 CLEAR, then wraps
        window.sequence_lamps[5].command and window.sequence_lamps[5].command()
        assert lit() == [0]                    # indicators only: pressing does nothing
    finally:
        window.close()


def test_panel_jump_and_stop_toggles_are_the_cpu_switches(panel):
    window, cpu = panel
    cpu.switches = set()
    window.jump_switches[1]._click()           # flip JUMP 1 on the panel
    window.stop_switches[6]._click()
    assert cpu.switches == {1, 6}
    window.jump_switches[1]._click()
    assert cpu.switches == {6}
    cpu.switches.add(3)                        # flipped on the main window
    window.refresh()
    assert window.jump_switches[3].on and not window.jump_switches[1].on
    cpu.stop("STOP SWITCH", 6)
    window.refresh()
    assert [n for n, lamp in window.stop_lamps.items() if lamp.lit] == [6]
    cpu.restart()
    window.refresh()
    assert not any(lamp.lit for lamp in window.stop_lamps.values())


def test_green_run_lamp_lights_while_running(tk_root):
    cpu = CPU()
    state = {"running": False}
    window = open_panel(tk_root, lambda: cpu, actions={"RUNNING": lambda: state["running"]})
    try:
        window.refresh()
        assert not window.run_lamp.lit
        state["running"] = True
        window.refresh()
        assert window.run_lamp.lit
        state["running"] = False
        window.refresh()
        assert not window.run_lamp.lit
    finally:
        window.close()


def test_u_shows_the_instruction_register(panel):
    from uyk7.isa import encode_format_i
    window, cpu = panel
    window.select_register("U")
    assert not any(any(c) for c in lit_bits(window).values())   # reset: U = 0
    word = encode_format_i(0o10, a=0, k=0, y=5)                 # LA A0, =5
    cpu.mem.write(0, word)
    cpu.step()
    assert cpu.u == word
    window.refresh()
    assert [b for b, c in lit_bits(window).items() if any(c)] == [
        b for b in range(31, -1, -1) if word >> b & 1]
    assert f"{word:011o}" in window.screen.get("1.0", tk.END)
    window.cp_lamps[31][0].command()                            # lamps flip U bits
    assert cpu.u == word ^ (1 << 31)
    window.clear_register()
    assert cpu.u == 0


def test_y_m_d_q_r_follow_execution():
    from uyk7.isa import encode_format_i, encode_format_ii
    from uyk7.memory import Memory
    cpu = CPU(Memory(4096))
    cpu.regs.b[1] = 2
    cpu.mem.write(0o102, 0x1234_8765)
    cpu.mem.write(0, encode_format_i(0o10, a=0, k=1, b=1, y=0o100))   # LA A0, 100,B1 k1
    cpu.step()
    assert cpu.y == 0o102 and cpu.m == 0o102
    assert cpu.d == 0xFFFF_8765 and cpu.q == 0                       # created: lower half, SE
    cpu.mem.write(1, encode_format_i(0o10, a=1, k=0, y=7))           # LA A1, =7 (no memory)
    cpu.step()
    assert cpu.d == 7 and cpu.m == 0o102                             # M: nothing sent
    cpu.mem.write(0o200, 11)
    cpu.mem.write(0o201, 22)
    cpu.mem.write(2, encode_format_ii(0o05, 2, 0, y=0o200))          # DL A2, 200 (two words)
    cpu.step()
    assert (cpu.y, cpu.d, cpu.q) == (0o200, 11, 22) and cpu.m == 0o201
    cpu.mem.write(3, encode_format_i(0o24, a=0, k=3, y=0o300))       # SA A0, 300
    cpu.step()
    assert cpu.y == cpu.m == 0o300 and cpu.d == cpu.regs.a[0]


def test_r_is_the_repeat_counter():
    from uyk7.isa import encode_format_i, encode_format_ii
    from uyk7.memory import Memory
    cpu = CPU(Memory(4096))
    cpu.regs.b[7] = 5
    cpu.mem.write(0, encode_format_ii(0o07, 4, 6, sy=1))             # RP (no early stop)
    cpu.mem.write(1, encode_format_i(0o14, a=0, k=0, y=1))           # AA A0, =1
    cpu.step()
    assert cpu.regs.a[0] == 5 and cpu.r == 0 and cpu.regs.p == 2
