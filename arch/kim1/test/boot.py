#!/usr/bin/env python3
"""Boot the GeckOS KIM-1 ROM in kim1emu and type at its console.

The KIM-1 monitor runs in its native bit-banged TTY mode (no I/O bridge),
as on real hardware: a carriage return lets it measure the baud rate, then
"A000 G" starts GeckOS.  The $1700 6530 timer interrupt is jumpered to IRQ.

usage: boot.py [--keys TEXT] [--ms N] [--baud B] [--timer-irq none|irq|nmi]
  TEXT is typed after boot, one character every few milliseconds
  (use \\r for Return, | to pause 4 s); N is the emulated time to run in
  milliseconds.
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
sys.path.insert(0, str(WORKSPACE))
from kim1emu.kim1 import KIM1Emulator  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--keys", default="")
ap.add_argument("--ms", type=int, default=1500)
ap.add_argument("--baud", type=int, default=9600)
ap.add_argument("--timer-irq", default="irq")
ap.add_argument("--gap", type=int, default=37, help="ms between typed keys")
ap.add_argument("--rom", default=str(HERE.parent / "rom.bin"))
ap.add_argument("--sd", help="SD card image (FAT32)")
ap.add_argument("--save-sd", action="store_true", help="write the card image back afterwards")
a = ap.parse_args()

emu = KIM1Emulator(rom_002=(WORKSPACE / "kim1emu/6530-002.bin").read_bytes(),
                   rom_003=(WORKSPACE / "kim1emu/6530-003.bin").read_bytes())
emu.io_bridge_mode = "none"
io = emu.bus.io
io.serial_rx_baud = a.baud
io.serial_xonxoff = True              # the terminal honours XON/XOFF
io.set_timer_irq(a.timer_irq)
io.riot_002.input_a &= 0xFE          # TTY (not keypad) mode
emu.set_sd_interface("sdcard6502")
if a.sd:
    emu.load_sd_image(a.sd)
emu.reset()
emu.load_binary(a.rom, 0xA000)
out = []
io.serial_tx_callback = lambda ch: out.append(chr(ch))

cycles = [0]
tick = emu.bus.tick


def counting_tick(n=1):
    cycles[0] += n
    tick(n)


emu.bus.tick = counting_tick


def run_ms(ms):
    end = cycles[0] + ms * 1000
    while cycles[0] < end and not emu.cpu.halted:
        emu.run(max_steps=2000)


def type_text(text, gap_ms=60):
    for ch in text:
        if ch == "|":            # in --keys: pause for a slow command
            run_ms(4000)
            continue
        emu.push_input(ch)
        run_ms(gap_ms)


# Give the monitor time to answer each key: about 12 characters' worth.
boot_gap = max(60, 12 * 10 * 1000 // a.baud)
run_ms(50)
type_text("\r", boot_gap)            # monitor measures the baud rate
run_ms(50)
type_text("A000 G", boot_gap)        # start GeckOS
run_ms(a.ms)
keys = a.keys.encode().decode("unicode_escape")
if keys:
    type_text(keys, gap_ms=a.gap)
    run_ms(a.ms)
if a.sd and a.save_sd:
    emu.save_sd_image(a.sd)
text = "".join(out).replace("\x00", "")
print(text)
print(f"\n[{cycles[0] / 1e6:.2f} s emulated, pc=${emu.cpu.pc:04X}, "
      f"halted={emu.cpu.halted} {emu.last_error or ''}]")
