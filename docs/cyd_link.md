# CYD panel link, protocol v1

The UYK-7 toy has one CYD (ESP32-2432S028R, 2.8" 240 x 320 touch screen) per bay, each
drawing the maintenance panel. `uyk7 --gui --cyd` makes the emulator mirror its panel onto
them over Wi-Fi. Emulator side: `src/uyk7/link.py`. CYD side: `fw/uyk7_cyd_panel` in the
UYK7-toy repository.

## Transport

- UDP on the home Wi-Fi. Python standard library only; no threads (the socket is polled from Tk).
- The emulator listens on **UDP 47070** (HELLO and EVENT from the CYDs).
- Each CYD listens on **UDP 47071** (STATE from the emulator).
- The CYD finds the emulator by mDNS name `UYK7-Toy.local`, falling back to a fixed IP in its `secrets.h`.
  The emulator learns each CYD's address from its HELLOs.
- Bays: 1 = A1, 2 = A2. Both currently show the same emulator panel.

All packets start `"U7"`, version `1`, type, bay. Multi-byte numbers are little-endian.

## Positions

- Lamps are the toy PCB designators **D1-D169** (`hw/led_pcb/led_matrix_map.csv`).
- Toggles are **S1-S22** (`hw/led_pcb/faceplate_toggles.csv`).
- Bit n-1 of a bit field is position n: D1 is bit 0 of the first byte, D8 bit 7, D9 bit 0 of the next.
- The emulator panel has 133 of the 147 lamp positions (all but the power panel, D128-D141) and 10 switches.
  `LAMP_MAP` / `TOGGLE_MAP` in `link.py` list them.
- Positions the emulator does not drive are left to the CYD to animate by itself. The "driven" masks say which ones are driven.

| Switch | Emulator |
|---|---|
| S2 | MAINT OP |
| S12-S14 | STOP 5-7 toggles |
| S15-S17 | JUMP 1-3 |
| S18 | STOP (momentary down) |
| S19 | LSO START (latching up, momentary down) |
| S20 | MASTER CLEAR (momentary down) |

## STATE (emulator to CYD): 63 bytes

Sent 20 times a second, immediately after a change, and immediately after each EVENT (to carry the ack).

| Offset | Size | Field |
|---|---|---|
| 0 | 2 | `"U7"` |
| 2 | 1 | version = 1 |
| 3 | 1 | type = 1 |
| 4 | 1 | bay |
| 5 | 2 | seq (u16, counts STATEs to this CYD) |
| 7 | 2 | ack = seq of the last EVENT applied from this CYD |
| 9 | 22 | lamps lit, D1-D169 (lit includes IND TEST) |
| 31 | 22 | lamp driven mask: 1 = the emulator owns the lamp, 0 = the CYD animates it |
| 53 | 6 | toggles S1-S22, 2 bits each (S1 = bits 0-1): 0 down, 1 up, 2 middle |
| 59 | 3 | toggle driven mask, S1-S22 |
| 62 | 1 | flags: bit 0 power (emulator up), bit 1 RUN lamp, bit 2 lamp test |

## HELLO (CYD to emulator): 5 bytes

`"U7"`, 1, type 2, bay. Sent once a second, always. It serves as the CYD's keepalive.
The emulator forgets a CYD after 5 s of silence.

## EVENT (CYD to emulator): 10 bytes

| Offset | Size | Field |
|---|---|---|
| 0 | 4 | `"U7"`, 1, type 3 |
| 4 | 1 | bay |
| 5 | 2 | seq (u16, +1 per new event) |
| 7 | 1 | kind: 1 lamp press, 2 toggle set |
| 8 | 1 | id: D number (kind 1) or S number (kind 2) |
| 9 | 1 | value: kind 1 = 1 pressed / 0 released; kind 2 = 0 down / 1 up / 2 middle |

- The CYD sends its events **in order, one at a time**. It resends the oldest unacked one every 200 ms (up to 5 times) until a STATE arrives with `ack` equal to its seq, then sends the next.
- The emulator applies an event once. A resend carries the same seq and is only re-acked.
- A lamp touch is a press followed by a release, exactly like a mouse click on the panel (IND TEST lights everything while held).
- A toggle event gives the position wanted. For STOP, LSO START and MASTER CLEAR, "down" is the momentary action; they spring back to the middle by themselves.

## Link loss

If the CYD hears no STATE for 2 s, it goes back to its own local demo and shows a "no link" mark. It keeps sending HELLOs and picks up again when STATE returns.

## Testing without a CYD

`tests/test_link.py` runs the emulator end against a fake CYD on the loopback interface.
On Windows the first `--cyd` run asks for firewall permission for Python on private networks. Allow it.
