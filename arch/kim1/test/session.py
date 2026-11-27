#!/usr/bin/env python3
"""Boot GeckOS with a card image, then run shell commands one after another,
typing each as soon as the prompt appears, and report how long each took.

usage: session.py CARD.img COMMAND...
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
sys.path.insert(0, str(WORKSPACE))
from kim1emu.kim1 import KIM1Emulator  # noqa: E402

card, commands = sys.argv[1], sys.argv[2:]
emu = KIM1Emulator(rom_002=(WORKSPACE / "kim1emu/6530-002.bin").read_bytes(),
                   rom_003=(WORKSPACE / "kim1emu/6530-003.bin").read_bytes())
emu.io_bridge_mode = "none"
io = emu.bus.io
io.serial_rx_baud = 9600
io.serial_xonxoff = True              # the terminal honours XON/XOFF
io.set_timer_irq("irq")
io.riot_002.input_a &= 0xFE
emu.set_sd_interface("sdcard6502")
import os
io.sd.card_type = os.environ.get("CARDTYPE", "sdhc")   # sdhc, sdsc, sdsc-v1
emu.load_sd_image(card)
emu.reset()
emu.load_binary(HERE.parent / "rom.bin", 0xA000)
cycles = [0]
tick = emu.bus.tick


def counting_tick(n=1):
    cycles[0] += n
    tick(n)


emu.bus.tick = counting_tick
out = []
io.serial_tx_callback = lambda ch: out.append(chr(ch))


def text():
    return "".join(out).replace("\x00", "")


TRACE = os.environ.get("TRACE")
NAMES = {0xe003: "open", 0xe012: "delete", 0xe015: "rename", 0xe018: "mkdir",
         0xe01b: "rmdir", 0xe01e: "opendir", 0xe024: "stat"}
if TRACE:
    emu.breakpoints = set(NAMES)


def cstr(a):
    ram = emu.bus.ram
    out = b""
    while ram[a] and len(out) < 80:
        out += bytes([ram[a]])
        a += 1
    return out.decode("latin-1")


def step():
    emu.run(max_steps=1000)
    if TRACE and emu.cpu.pc in NAMES:
        ram = emu.bus.ram
        p1 = ram[0x5f2] | ram[0x5f3] << 8
        print(f"  [{NAMES[emu.cpu.pc]} {cstr(p1)!r} mode={ram[0x5fc]:02x}]")
        bp = emu.breakpoints
        emu.breakpoints = set()
        emu.run(max_steps=1)
        emu.breakpoints = bp


def run_until(cond, limit_s):
    end = cycles[0] + int(limit_s * 1e6)
    while cycles[0] < end and not cond():
        step()


def type_line(line, gap_ms=100):
    for ch in line + "\r":
        emu.push_input(ch)
        end = cycles[0] + gap_ms * 1000
        while cycles[0] < end:
            step()


run_until(lambda: False, 0.05)
type_line("", 60)                          # monitor measures the baud rate
for ch in "A000 G":
    emu.push_input(ch)
    run_until(lambda: False, 0.06)
run_until(lambda: '"b:lsh -d b:":' in text(), 30)
t0 = cycles[0]
run_until(lambda: text().split('"b:lsh -d b:":')[-1].rstrip().endswith("ok!"), 30)
print(f"[lsh loaded in {(cycles[0] - t0) / 1e6:.2f} s]")
import os
run_until(lambda: False, float(os.environ.get("SETTLE", "0")))
for c in commands:
    run_until(lambda: False, float(os.environ.get("GAP", "0.5")))
    start = len(text())
    type_line(c)
    t1 = cycles[0]
    run_until(lambda: text()[start:].rstrip().endswith("#"), float(os.environ.get("TIMEOUT", "60")))
    print(f"--- {c}   [{(cycles[0] - t1) / 1e6:.2f} s]")
    print(text()[start:].replace("\r", "").strip().rstrip("#").rstrip())
run_until(lambda: False, float(os.environ.get("GAP", "0.5")) + 2)  # let writes finish
emu.save_sd_image(card)
