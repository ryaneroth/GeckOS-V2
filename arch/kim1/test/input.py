#!/usr/bin/env python3
"""Console input test: type at the worst moments and check nothing is lost.

Boots GeckOS in kim1emu, then sends whole lines at full 9600-baud speed
(as a paste, or a terminal releasing typed-ahead keys would):

  1. type-ahead: "echo two" sent while "ls" is still loading and printing
  2. at the prompt: "echo three" sent the moment the prompt appears
  3. paste: "echo four" and "echo five" back to back

With XONXOFF=1 the emulated terminal honours XON/XOFF, as a terminal set to
software flow control does; LAG=n lets n more characters out after XOFF.

usage: input.py CARD.img
"""
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[3]
sys.path.insert(0, str(WORKSPACE))
from kim1emu.kim1 import KIM1Emulator  # noqa: E402

card = sys.argv[1]
emu = KIM1Emulator(rom_002=(WORKSPACE / "kim1emu/6530-002.bin").read_bytes(),
                   rom_003=(WORKSPACE / "kim1emu/6530-003.bin").read_bytes())
emu.io_bridge_mode = "none"
io = emu.bus.io
io.serial_rx_baud = 9600
io.set_timer_irq("irq")
io.riot_002.input_a &= 0xFE
emu.set_sd_interface("sdcard6502")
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


def run(seconds, until=None):
    end = cycles[0] + int(seconds * 1e6)
    while cycles[0] < end:
        emu.run(max_steps=500)
        if until and until():
            return True
    return False


def send(s):
    """Queue characters to arrive back to back at full line speed."""
    io.queue_serial_text(s)


def prompt_after(n):
    t = text()[n:].replace("\r", "").replace("\n", "")
    return t.rstrip().endswith("#")


# the terminal's flow control is on throughout (the monitor never sends
# XON or XOFF, so it does not notice)
io.serial_xonxoff = os.environ.get("XONXOFF") == "1"
io.serial_xoff_lag = int(os.environ.get("LAG", "0"))
run(0.05)
send("\r")
run(0.06)
for ch in "A000 G":
    send(ch)
    run(0.06)
run(30, lambda: '"b:lsh -d b:":' in text())
run(30, lambda: text().split('"b:lsh -d b:":')[-1].rstrip().endswith("ok!"))
run(1)
results = {}

# 1. type-ahead during ls
n = len(text())
send("ls\r")
run(0.3)
send("echo two\r")
run(15, lambda: "two" in text()[n:])
results["type-ahead during ls"] = "two" in text()[n:]

# 2. the moment the prompt appears
run(10, lambda: prompt_after(n) and "two" in text()[n:])
n = len(text())
send("ls\r")
run(15, lambda: "free" in text()[n:] and prompt_after(n))
m = len(text())
send("echo three\r")
run(5, lambda: "three" in text()[m:])
results["at the prompt after ls"] = "three" in text()[m:]

# 3. a paste of two lines
run(3)
m = len(text())
send("echo four\recho five\r")
run(8, lambda: "five" in text()[m:])
results["paste of two lines"] = "four" in text()[m:] and "five" in text()[m:]

for k, v in results.items():
    print(f"{'ok  ' if v else 'LOST'} {k}")
print("--- console")
print(text()[-600:].replace("\r", ""))
sys.exit(0 if all(results.values()) else 1)
